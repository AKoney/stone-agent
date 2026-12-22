"""带版本校验的 JSONL 会话持久化存储。

每个会话保存为单个 ``<session_id>.jsonl`` 文件：
- 第 1 行为 ``session/header``，记录格式版本、会话 ID、工作区路径和模型名（绝不写入 API Key）；
- 第 2 行起为逐行追加的 ``SessionEvent``。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from stone_agent.session.codec import event_from_json, event_to_json
from stone_agent.session.events import SessionEvent
from stone_agent.session.log import SessionLog
from stone_agent.session.repair import repair_session_log

SESSION_FORMAT_VERSION = 2
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def default_sessions_dir() -> Path:
    return Path.home() / ".stone-agent" / "sessions"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_session_id(session_id: str) -> str:
    if not session_id or not _SESSION_ID_PATTERN.match(session_id) or session_id in (".", ".."):
        raise ValueError(f"无效的会话 ID: {session_id!r}")
    return session_id


@dataclass(frozen=True)
class SessionHeader:
    session_id: str
    workspace: str
    provider: str
    model: str
    created_at: str
    format_version: int = field(default=SESSION_FORMAT_VERSION, init=False)

    def to_json(self) -> str:
        return json.dumps(
            {
                "kind": "session/header",
                "format_version": self.format_version,
                "session_id": self.session_id,
                "workspace": self.workspace,
                "provider": self.provider,
                "model": self.model,
                "created_at": self.created_at,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, line: str, *, expected_session_id: str | None = None) -> SessionHeader:
        raw = json.loads(line)
        if not isinstance(raw, dict) or raw.get("kind") != "session/header":
            raise ValueError("会话文件缺少有效的 session/header 头")
        version = raw.get("format_version")
        if type(version) is not int or version != SESSION_FORMAT_VERSION:
            raise ValueError(f"不支持的会话格式版本 {version!r}，当前只支持 v{SESSION_FORMAT_VERSION}")
        session_id = _validate_session_id(str(raw.get("session_id", "")))
        if expected_session_id is not None and session_id != expected_session_id:
            raise ValueError(f"会话归属不匹配：期望 {expected_session_id}，实际为 {session_id}")
        workspace = raw.get("workspace")
        provider = raw.get("provider")
        model = raw.get("model")
        created_at = raw.get("created_at")
        if not isinstance(workspace, str) or not isinstance(provider, str) or not isinstance(model, str):
            raise ValueError("session/header 字段类型无效")
        if not isinstance(created_at, str):
            raise ValueError("session/header created_at 必须为字符串")
        return cls(
            session_id=session_id,
            workspace=workspace,
            provider=provider,
            model=model,
            created_at=created_at,
        )


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    workspace: str
    provider: str
    model: str
    created_at: str
    event_count: int
    last_turn: int
    preview: str


class SessionBusyError(BlockingIOError):
    """另一个入口正在写入这个会话。"""


class _JsonlWriter:
    """写入期间独占会话锁，关闭时释放锁并保留锁文件。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = path.with_suffix(".lock").open("a+b")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            self.close()
            raise SessionBusyError(f"会话 {path.stem} 正被占用，请先关闭其他入口或只读查看") from error
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self._lock.close()

    def write(self, event: SessionEvent) -> None:
        line = event_to_json(event)
        # 写入前确认记录可以按相同协议读回。
        event_from_json(line)
        payload = (line + "\n").encode("utf-8")
        # 不使用 O_CREAT。日志意外消失时禁止从中途序号创建无头文件。
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            if os.write(fd, payload) != len(payload):
                raise OSError(f"会话 {self.path.stem} 第 {event.seq + 1} 行未完整写入")
            # 调用开始记录必须先于工具产生的外部副作用。
            if event.type in ("tool/call", "tool/result"):
                os.fsync(fd)
        finally:
            os.close(fd)


class JsonlSessionStore:
    """基于本地 JSONL 文件的会话创建、追加、校验与恢复。"""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or default_sessions_dir()).expanduser().resolve()

    def path_for(self, session_id: str) -> Path:
        return self.root / f"{_validate_session_id(session_id)}.jsonl"

    def create(
        self,
        workspace: Path | str,
        *,
        provider: str,
        model: str,
        session_id: str | None = None,
    ) -> tuple[SessionHeader, SessionLog]:
        self.root.mkdir(parents=True, exist_ok=True)
        resolved_id = _validate_session_id(session_id or uuid4().hex[:12])
        path = self.path_for(resolved_id)
        header = SessionHeader(
            session_id=resolved_id,
            workspace=str(Path(workspace).expanduser().resolve()),
            provider=provider,
            model=model,
            created_at=_utc_now_iso(),
        )
        writer = _JsonlWriter(path)
        try:
            with path.open("xb") as handle:
                handle.write((header.to_json() + "\n").encode("utf-8"))
            return header, SessionLog(writer=writer)
        except BaseException:
            writer.close()
            raise

    def _read(self, path: Path, writer: _JsonlWriter | None = None) -> tuple[SessionHeader, SessionLog]:
        number = 1
        with path.open("rb") as source:
            def events() -> Iterator[SessionEvent]:
                nonlocal number
                for line in source:
                    number += 1
                    if not line.endswith(b"\n"):
                        if writer is None:
                            return
                        raise ValueError("行未写完，已保留原文件，请核对后修复")
                    yield event_from_json(line.decode("utf-8"))

            try:
                first = source.readline()
                if not first.endswith(b"\n"):
                    raise ValueError("缺少完整文件头")
                header = SessionHeader.from_json(first.decode("utf-8"), expected_session_id=path.stem)
                return header, SessionLog(events(), writer=writer)
            except (ValueError, TypeError, KeyError) as error:
                raise ValueError(f"会话 {path.stem} 第 {number} 行无效：{error}") from error

    def snapshot(self, session_id: str) -> tuple[SessionHeader, SessionLog]:
        """只查看已完整写入的行。不会获取写锁或修复日志。"""
        header, session = self._read(self.path_for(session_id))
        session.close()
        return header, session

    def open(self, session_id: str) -> tuple[SessionHeader, SessionLog]:
        """独占恢复并续写，直到 session.close() 释放写锁。"""
        path = self.path_for(session_id)
        if not path.is_file():
            raise FileNotFoundError(f"找不到会话: {session_id}")
        writer = _JsonlWriter(path)
        try:
            header, session = self._read(path, writer)
            repair_session_log(session)
            return header, session
        except BaseException:
            writer.close()
            raise

    def list_sessions(self) -> list[SessionSummary]:
        """列出目录中全部有效会话，按创建时间倒序排列。"""
        if not self.root.is_dir():
            return []
        summaries: list[SessionSummary] = []
        for path in sorted(self.root.glob("*.jsonl")):
            session_id = path.stem
            try:
                header, session = self.snapshot(session_id)
            except (OSError, ValueError):
                continue
            preview = ""
            for event in session.events:
                for message in event.input_messages:
                    if message.source == "user" and message.text:
                        preview = message.text.splitlines()[0][:80]
                        break
                if preview:
                    break
            summaries.append(
                SessionSummary(
                    session_id=header.session_id,
                    workspace=header.workspace,
                    provider=header.provider,
                    model=header.model,
                    created_at=header.created_at,
                    event_count=len(session.events),
                    last_turn=session.last_turn,
                    preview=preview,
                )
            )
        summaries.sort(key=lambda item: item.created_at, reverse=True)
        return summaries

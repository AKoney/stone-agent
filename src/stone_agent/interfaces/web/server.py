"""在本机浏览器中配置并使用 StoneAgent。"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from threading import Lock

from stone_agent.config import parse_context_budget
from stone_agent.context.budget import ContextBudgetExceeded
from stone_agent.core import run_agent
from stone_agent.core.cancellation import Cancellation
from stone_agent.interfaces.interaction import (
    context_summary,
    create_persisted_agent,
    resume_persisted_agent,
    transcript,
)
from stone_agent.providers.deepseek import MODELS
from stone_agent.session.storage import JsonlSessionStore, SessionBusyError

ASSETS = files("stone_agent.interfaces.web").joinpath("assets")
HOST = "127.0.0.1"


class WebSession:
    def __init__(self, session_dir: Path | None = None) -> None:
        self.lock = Lock()
        self._request_lock = Lock()
        self._request_id: str | None = None
        self.store = JsonlSessionStore(session_dir)
        self.agent = None
        self.session_id = ""
        self.workspace = ""
        self.model = MODELS[0]

    def status(self) -> dict:
        return {
            "configured": self.agent is not None,
            "sessionId": self.session_id,
            "workspace": self.workspace,
            "model": self.model,
            "contextSummary": context_summary(self.agent.session.events) if self.agent else "",
            "messages": transcript(self.agent.session.events) if self.agent else [],
        }

    def list_sessions(self) -> dict:
        return {"sessions": [asdict(item) for item in self.store.list_sessions()]}

    def configure(self, data: dict) -> dict:
        path = data.get("workspace")
        key = data.get("apiKey")
        model = data.get("model", MODELS[0])
        if not isinstance(path, str) or not path.strip():
            raise ValueError("请输入工作区路径。")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("请输入 DeepSeek API Key。")
        if model not in MODELS:
            raise ValueError("请选择支持的 DeepSeek 模型。")
        workspace = Path(path.strip()).expanduser().resolve()
        if not workspace.is_dir():
            raise ValueError("找不到这个工作区目录，请检查路径。")
        budget = parse_context_budget(data["contextBudget"]) if "contextBudget" in data else None
        header, agent = create_persisted_agent(self.store, workspace, key.strip(), model, context_budget=budget)
        self.disconnect()
        self.agent = agent
        self.session_id = header.session_id
        self.workspace = header.workspace
        self.model = model
        return self.status()

    def resume(self, data: dict) -> dict:
        session_id = data.get("sessionId")
        key = data.get("apiKey")
        model = data.get("model")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("请选择要恢复的会话 ID。")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("请输入 DeepSeek API Key。")
        if model is not None and model not in MODELS:
            raise ValueError("请选择支持的 DeepSeek 模型。")
        budget = parse_context_budget(data["contextBudget"]) if "contextBudget" in data else None
        header, agent = resume_persisted_agent(
            self.store, session_id.strip(), key.strip(), model=model, context_budget=budget,
        )
        self.disconnect()
        self.agent = agent
        self.session_id = header.session_id
        self.workspace = header.workspace
        self.model = agent.model.model
        return self.status()

    def chat(self, data: dict) -> dict:
        if self.agent is None:
            raise ValueError("请先配置工作区和 API Key。")
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("请输入消息。")
        request_id = data.get("requestId")
        if request_id is not None and not isinstance(request_id, str):
            raise ValueError("请求 ID 必须是字符串。")
        with self._request_lock:
            self._request_id = request_id
        try:
            run_agent(self.agent, message.strip())
        except Cancellation as error:
            return {
                **self.status(),
                "cancelled": True,
                "reason": error.reason,
                "hasPending": self.agent.inbox.has_pending,
            }
        finally:
            with self._request_lock:
                self._request_id = None
            if self.agent.session.closed:
                self.disconnect()
        return self.status()

    def cancel(self, request_id: str | None = None) -> dict:
        # chat 持有会话锁。取消单独同步，避免迟到的停止请求中断下一次对话。
        with self._request_lock:
            if request_id is not None and request_id != self._request_id:
                return {"cancelled": False}
            agent = self.agent
            return {"cancelled": agent.cancel("user", keep_inbox=True) if agent else False}

    def disconnect(self) -> dict:
        if self.agent is not None:
            self.agent.session.close()
        self.agent = None
        self.session_id = ""
        self.workspace = ""
        return self.status()


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port: int, session_dir: Path | None = None) -> None:
        self.session = WebSession(session_dir)
        super().__init__((HOST, port), Handler)
        self.authority = f"{HOST}:{self.server_port}"
        self.url = f"http://{self.authority}"

    def server_close(self) -> None:
        super().server_close()
        with self.session.lock:
            self.session.disconnect()


class Handler(BaseHTTPRequestHandler):
    server: LocalServer

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _respond(self, status: HTTPStatus, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: HTTPStatus, data: dict) -> None:
        self._respond(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if self.headers.get("Host") != self.server.authority:
            self._json(HTTPStatus.FORBIDDEN, {"error": "请使用启动时显示的本机地址。"})
            return
        if self.path == "/api/status":
            with self.server.session.lock:
                data = self.server.session.status()
            self._json(HTTPStatus.OK, data)
            return
        if self.path == "/api/sessions":
            data = self.server.session.list_sessions()
            self._json(HTTPStatus.OK, data)
            return
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.css": ("app.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/logo.png": ("logo.png", "image/png"),
        }
        if self.path not in assets:
            self._json(HTTPStatus.NOT_FOUND, {"error": "页面不存在。"})
            return
        filename, content_type = assets[self.path]
        self._respond(HTTPStatus.OK, (ASSETS / filename).read_bytes(), content_type)

    def do_POST(self) -> None:
        if self.headers.get("Host") != self.server.authority or self.headers.get("Origin") != self.server.url:
            self._json(HTTPStatus.FORBIDDEN, {"error": "请求必须来自本机 Agent 页面。"})
            return
        session = self.server.session
        routes = {"/api/configure": session.configure, "/api/resume": session.resume, "/api/chat": session.chat}
        if self.path not in (*routes, "/api/disconnect", "/api/cancel"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "操作不存在。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.path == "/api/cancel" and length == 0:
                self._json(HTTPStatus.OK, session.cancel())
                return
            if not 0 < length <= 1024 * 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "请求格式有误。"})
            return

        if self.path == "/api/cancel":
            self._json(HTTPStatus.OK, session.cancel(data.get("requestId")))
            return

        with session.lock:
            try:
                result = session.disconnect() if self.path == "/api/disconnect" else routes[self.path](data)
            except (ValueError, FileNotFoundError) as error:
                status, result = HTTPStatus.BAD_REQUEST, {"error": str(error)}
            except SessionBusyError as error:
                status, result = HTTPStatus.CONFLICT, {"error": str(error)}
            except OSError:
                status, result = HTTPStatus.INTERNAL_SERVER_ERROR, {
                    "error": "会话或工作区读写失败，请检查后重新打开会话。",
                    **session.status(),
                }
            except ContextBudgetExceeded as error:
                status, result = HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error), **session.status()}
            except RuntimeError as error:
                status, result = HTTPStatus.BAD_GATEWAY, {"error": str(error), **session.status()}
            else:
                status = HTTPStatus.OK
        self._json(status, result)


def main() -> None:
    parser = argparse.ArgumentParser(prog="./execute", description="启动 StoneAgent 本地网页")
    parser.add_argument("--port", type=int, default=8765, help="本地端口，填 0 自动选择")
    args = parser.parse_args()
    try:
        server = LocalServer(args.port)
    except (OSError, OverflowError) as error:
        parser.error(f"无法启动本地服务：{error}")
    with server:
        print(f"StoneAgent · {server.url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()

"""把只读文件工具绑定到用户选定的工作区。"""

import json
import stat
from itertools import islice
from pathlib import Path

from stone_agent.tools import ToolOutcome, ToolRegistry, ToolSpec

MAX_FILE_CHARS = 64 * 1024
MAX_DIRECTORY_ENTRIES = 200
MAX_SEARCH_RESULTS = 20
MATCH_PREVIEW_CHARS = 240


def workspace_tools(root: Path) -> ToolRegistry:
    root = root.resolve()

    def resolve(path: str) -> Path:
        if not isinstance(path, str):
            raise ValueError("path 必须是字符串")
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise ValueError("路径超出了工作区")
        return target

    def read_text(path: str) -> tuple[str, bool]:
        target = resolve(path)
        if not target.is_file():
            raise ValueError("找不到可读取的普通文件")
        with target.open(encoding="utf-8") as source:
            text = source.read(MAX_FILE_CHARS + 1)
        return text[:MAX_FILE_CHARS], len(text) > MAX_FILE_CHARS

    def read_file(arguments: dict) -> ToolOutcome:
        text, truncated = read_text(arguments["path"])
        if truncated:
            text += "\n[文件内容已截断]"
        return ToolOutcome(output=text)

    def read_lines(arguments: dict) -> ToolOutcome:
        start = arguments["start_line"]
        end = arguments["end_line"]
        if type(start) is not int or type(end) is not int or not 1 <= start <= end:
            raise ValueError("行号必须是正整数，结束行不得小于起始行")
        text, truncated = read_text(arguments["path"])
        lines = text.splitlines()
        if truncated and not text.endswith("\n"):
            lines = lines[:-1]
        output = "\n".join(f"{number}: {line}" for number, line in enumerate(lines[start - 1:end], start))
        if truncated and end > len(lines):
            output = "\n".join(filter(None, (output, "[扫描到的文件内容已截断]")))
        return ToolOutcome(output=output or "[指定范围内没有可读的行]")

    def search_text(arguments: dict) -> ToolOutcome:
        query = arguments["query"]
        if not isinstance(query, str) or not query.strip() or "\n" in query or "\r" in query:
            raise ValueError("query 必须是非空的单行文字")
        text, truncated = read_text(arguments["path"])
        matches = []
        for number, line in enumerate(text.splitlines(), 1):
            index = line.find(query)
            if index < 0:
                continue
            if len(matches) == MAX_SEARCH_RESULTS:
                matches.append("[匹配结果已截断]")
                break
            start = max(0, index - 50) if len(line) > MATCH_PREVIEW_CHARS else 0
            preview = line[start:start + MATCH_PREVIEW_CHARS]
            prefix = "…" if start else ""
            suffix = "…" if start + len(preview) < len(line) else ""
            matches.append(f"{number}: {prefix}{preview}{suffix}")
        if not matches:
            matches.append("[没有匹配结果]")
        if truncated:
            matches.append("[仅搜索了文件开头的可读取范围]")
        return ToolOutcome(output="\n".join(matches))

    def file_info(arguments: dict) -> ToolOutcome:
        target = resolve(arguments["path"])
        info = target.stat()
        result = {"path": str(target.relative_to(root))}
        if stat.S_ISREG(info.st_mode):
            result.update(kind="file", size_bytes=info.st_size)
        elif stat.S_ISDIR(info.st_mode):
            result.update(kind="directory")
        else:
            raise ValueError("只支持普通文件或目录")
        return ToolOutcome(output=json.dumps(result, ensure_ascii=False))

    def list_files(arguments: dict) -> ToolOutcome:
        target = resolve(arguments["path"])
        entries = list(islice(target.iterdir(), MAX_DIRECTORY_ENTRIES + 1))
        names = sorted(entry.name for entry in entries[:MAX_DIRECTORY_ENTRIES])
        if len(entries) > MAX_DIRECTORY_ENTRIES:
            names.append("[目录列表已截断]")
        return ToolOutcome(output="\n".join(names) or "[空目录]")

    def parameters(**extra: dict) -> dict:
        return {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "相对于工作区的路径"}, **extra},
            "required": ["path", *extra],
        }

    tools = ToolRegistry()
    tools.register(ToolSpec("list_files", "列出工作区内的目录，可用 . 表示根目录", parameters(), list_files))
    tools.register(ToolSpec("read_file", "读取工作区内的 UTF-8 文本文件", parameters(), read_file))
    tools.register(ToolSpec("read_lines", "按行号读取 UTF-8 文本，包含起始行和结束行", parameters(
        start_line={"type": "integer", "minimum": 1},
        end_line={"type": "integer", "minimum": 1},
    ), read_lines))
    tools.register(ToolSpec("search_text", "在指定 UTF-8 文件中查找原样文字，返回匹配行号", parameters(
        query={"type": "string"},
    ), search_text))
    tools.register(ToolSpec("file_info", "查看文件或目录类型；普通文件还返回字节数", parameters(), file_info))
    return tools

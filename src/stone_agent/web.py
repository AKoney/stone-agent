"""在本机浏览器中配置并使用 StoneAgent。"""

from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from stone_agent.deepseek import MODELS
from stone_agent.interaction import create_agent, transcript
from stone_agent.runner import run_agent

ASSETS = Path(__file__).with_name("web_assets")
HOST = "127.0.0.1"


class WebSession:
    def __init__(self) -> None:
        self.lock = Lock()
        self.agent = None
        self.workspace = ""
        self.model = MODELS[0]

    def status(self) -> dict:
        return {
            "configured": self.agent is not None,
            "workspace": self.workspace,
            "model": self.model,
            "messages": transcript(self.agent.session.events) if self.agent else [],
        }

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
        self.agent = create_agent(workspace, key.strip(), model)
        self.workspace = str(workspace)
        self.model = model
        return self.status()

    def chat(self, data: dict) -> dict:
        if self.agent is None:
            raise ValueError("请先配置工作区和 API Key。")
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("请输入消息。")
        run_agent(self.agent, message.strip())
        return self.status()

    def disconnect(self) -> dict:
        self.agent = None
        self.workspace = ""
        return self.status()


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port: int) -> None:
        self.session = WebSession()
        super().__init__((HOST, port), Handler)
        self.authority = f"{HOST}:{self.server_port}"
        self.url = f"http://{self.authority}"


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
        routes = {"/api/configure": session.configure, "/api/chat": session.chat}
        if self.path not in (*routes, "/api/disconnect"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "操作不存在。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024 * 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "请求格式有误。"})
            return

        with session.lock:
            try:
                result = session.disconnect() if self.path == "/api/disconnect" else routes[self.path](data)
            except ValueError as error:
                status, result = HTTPStatus.BAD_REQUEST, {"error": str(error)}
            except OSError:
                status, result = HTTPStatus.BAD_REQUEST, {"error": "无法访问这个工作区目录。"}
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


if __name__ == "__main__":
    main()

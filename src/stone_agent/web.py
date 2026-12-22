"""兼容旧导入。新代码请使用 stone_agent.interfaces.web。"""

from stone_agent.interfaces.web import ASSETS, HOST, Handler, LocalServer, WebSession, main

__all__ = [
    "ASSETS",
    "HOST",
    "Handler",
    "LocalServer",
    "WebSession",
    "main",
]

if __name__ == "__main__":
    main()

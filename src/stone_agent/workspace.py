"""兼容旧导入。新代码请使用 stone_agent.tools.workspace。"""

from stone_agent.tools.workspace import (
    workspace_tools,
    MAX_FILE_CHARS,
    MAX_DIRECTORY_ENTRIES,
    MAX_SEARCH_RESULTS,
    MATCH_PREVIEW_CHARS,
)

__all__ = [
    "workspace_tools",
    "MAX_FILE_CHARS",
    "MAX_DIRECTORY_ENTRIES",
    "MAX_SEARCH_RESULTS",
    "MATCH_PREVIEW_CHARS",
]

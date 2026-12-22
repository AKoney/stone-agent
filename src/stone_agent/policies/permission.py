"""工作区路径边界。写入审批待单独实现。"""

from pathlib import Path


def resolve_workspace_path(root: Path, path: str) -> Path:
    """解析符号链接并限制到已规范化的工作区根目录。"""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path 必须是非空字符串")
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError("路径超出了工作区")
    return target

from __future__ import annotations

from pathlib import Path

SKIP_DIRS = {".git", ".obsidian", ".trash"}
MD_SUFFIXES = {".md", ".markdown"}


def iter_markdown_files(root: Path) -> list[Path]:
    """返回 root 下所有 Markdown 文件（绝对路径，按相对路径排序）。

    跳过：隐藏文件/目录、SKIP_DIRS、非 Markdown 后缀。只读，不跟随符号链接。
    """
    root = root.resolve()
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") or part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() not in MD_SUFFIXES:
            continue
        files.append(path)
    files.sort(key=lambda p: p.relative_to(root).as_posix())
    return files


def read_text(path: Path) -> str:
    """读取文本：依次尝试 UTF-8（含 BOM）、GB18030，最后宽松 UTF-8。"""
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")

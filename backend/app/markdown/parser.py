from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
INLINE_TAG_RE = re.compile(r"(?<!\S)#([\w\u4e00-\u9fff][\w\u4e00-\u9fff-]*)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


@dataclass
class Chunk:
    idx: int
    heading: str | None
    text: str
    char_start: int
    char_end: int


@dataclass
class ParsedNote:
    title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    body: str = ""
    chunks: list[Chunk] = field(default_factory=list)
    created_at: str | None = None


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        loaded = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}, text
    if not isinstance(loaded, dict):
        return {}, text
    return loaded, text[m.end():]


def _extract_title(frontmatter: dict[str, Any], body: str, fallback_title: str) -> str:
    title = str(frontmatter.get("title") or "").strip()
    if title:
        return title
    for line in body.splitlines():
        hm = HEADING_RE.match(line)
        if hm and len(hm.group(1)) == 1:
            return hm.group(2).strip()
    return fallback_title


def _extract_tags(frontmatter: dict[str, Any], body: str) -> list[str]:
    tags: list[str] = []
    fm_tags = frontmatter.get("tags")
    if isinstance(fm_tags, str):
        fm_tags = [t for t in re.split(r"[,，\s]+", fm_tags) if t]
    if isinstance(fm_tags, list):
        for t in fm_tags:
            t = str(t).strip().lstrip("#")
            if t and t not in tags:
                tags.append(t)
    for tm in INLINE_TAG_RE.finditer(body):
        t = tm.group(1)
        if t not in tags:
            tags.append(t)
    return tags


def split_chunks(body: str) -> list[Chunk]:
    """按二级及以下标题切块；首个标题前的内容作为 heading=None 的块。"""
    chunks: list[Chunk] = []
    buf: list[str] = []
    heading: str | None = None
    start = 0
    pos = 0

    def flush(end: int) -> None:
        nonlocal buf, heading, start
        text = "".join(buf).strip()
        if text or heading:
            chunks.append(
                Chunk(
                    idx=len(chunks),
                    heading=heading,
                    text=text,
                    char_start=start,
                    char_end=end,
                )
            )
        buf = []

    for line in body.splitlines(keepends=True):
        line_start = pos
        pos += len(line)
        hm = HEADING_RE.match(line.rstrip("\n"))
        if hm and len(hm.group(1)) >= 2:
            flush(line_start)
            heading = hm.group(2).strip()
            start = line_start
            continue
        buf.append(line)
    flush(pos)

    if not chunks:
        chunks = [
            Chunk(idx=0, heading=None, text=body.strip(), char_start=0, char_end=len(body))
        ]
    return chunks


def parse_markdown(text: str, fallback_title: str = "") -> ParsedNote:
    frontmatter, body = _parse_frontmatter(text)
    title = _extract_title(frontmatter, body, fallback_title)
    tags = _extract_tags(frontmatter, body)
    links: list[str] = []
    for lm in WIKILINK_RE.finditer(body):
        target = lm.group(1).strip()
        if target and target not in links:
            links.append(target)
    created_at = frontmatter.get("date") or frontmatter.get("created")
    return ParsedNote(
        title=title,
        frontmatter=frontmatter,
        tags=tags,
        links=links,
        body=body.strip(),
        chunks=split_chunks(body),
        created_at=str(created_at) if created_at is not None else None,
    )

from __future__ import annotations

import sqlite3
from typing import Callable

from .capabilities import ASRResult

ASRFn = Callable[[bytes, str], ASRResult]


def save_segments(
    conn: sqlite3.Connection,
    note_id: int,
    audio_id: int | None,
    result: ASRResult,
) -> int:
    """把 ASR 分段写入 transcript_segments（先删该笔记旧分段）。返回写入条数。"""
    conn.execute("DELETE FROM transcript_segments WHERE note_id = ?", (note_id,))
    conn.executemany(
        "INSERT INTO transcript_segments (note_id, audio_id, idx, start_s, end_s, text) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (note_id, audio_id, i, float(seg.start), float(seg.end), seg.text.strip())
            for i, seg in enumerate(result.segments)
        ],
    )
    return len(result.segments)


def list_segments(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT idx, start_s, end_s, text FROM transcript_segments "
        "WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def transcribe(
    audio_bytes: bytes,
    *,
    filename: str,
    asr_fn: ASRFn,
) -> ASRResult:
    """调用注入的 ASR 函数；空音频或空结果直接报错。"""
    if not audio_bytes:
        raise ValueError("empty audio")
    result = asr_fn(audio_bytes, filename)
    if not result.text and not result.segments:
        raise ValueError("asr returned empty result")
    return result


def segment_text_at(segments: list[dict], seconds: float) -> dict | None:
    """回放联动：给定播放时间，返回所在分段（用于高亮）。"""
    for seg in segments:
        if float(seg["start_s"]) <= seconds < max(float(seg["end_s"]), float(seg["start_s"]) + 0.01):
            return seg
    return None

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import asr, audio_store, repo
from .capabilities import ASRResult

AUDIO_RETENTION_DAYS = 90


@dataclass
class VoiceNote:
    note_id: int
    audio_id: int
    audio_path: str
    duration_s: float
    segment_count: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _safe_title(filename: str) -> str:
    stem = Path(filename).stem.strip()
    return stem or "语音笔记"


def create_voice_note(
    conn: sqlite3.Connection,
    data_dir: Path,
    *,
    audio_bytes: bytes,
    filename: str,
    result: ASRResult,
    duration_s: float = 0.0,
    source_id: int | None = None,
) -> VoiceNote:
    """把一次转写结果落成语音笔记：notes 一行 + audio_assets 一行 + transcript_segments。"""
    if source_id is None:
        source_id = repo.upsert_source(conn, "voice", "voice")
    now = _now()
    expires_at = _iso(now + timedelta(days=AUDIO_RETENTION_DAYS))
    suffix = Path(filename).suffix or ".bin"
    audio_path = audio_store.save_audio_bytes(data_dir, audio_bytes, suffix)

    full_text = result.text.strip()
    rel_path = f"voice/{now.strftime('%Y%m%dT%H%M%S%f')}-{audio_path.name}"
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (?, ?, ?, ?, 'voice', ?, ?, ?, ?, ?, 'pending')""",
        (
            source_id,
            rel_path,
            audio_path.name,
            _safe_title(filename),
            full_text,
            len(full_text),
            now.timestamp(),
            _iso(now),
            _iso(now),
        ),
    )
    note_id = int(cur.lastrowid)

    cur = conn.execute(
        "INSERT INTO audio_assets (note_id, file_path, original_name, duration_s, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (note_id, str(audio_path), filename, duration_s, _iso(now), expires_at),
    )
    audio_id = int(cur.lastrowid)

    seg_count = asr.save_segments(conn, note_id, audio_id, result)
    conn.commit()
    return VoiceNote(
        note_id=note_id,
        audio_id=audio_id,
        audio_path=str(audio_path),
        duration_s=duration_s,
        segment_count=seg_count,
    )


def get_transcript(conn: sqlite3.Connection, note_id: int) -> list[dict] | None:
    """返回转写分段（含回放时间点）；非语音笔记返回 None。"""
    row = conn.execute("SELECT note_type FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None or row["note_type"] != "voice":
        return None
    return asr.list_segments(conn, note_id)


def get_audio_asset(conn: sqlite3.Connection, note_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM audio_assets WHERE note_id = ? ORDER BY id DESC LIMIT 1", (note_id,)
    ).fetchone()
    return dict(row) if row else None


def update_transcript(
    conn: sqlite3.Connection, note_id: int, texts: list[str]
) -> list[dict]:
    """人工编辑转写文本：按 segments 顺序更新每段 text，并同步笔记 body。

    texts 与现有转写分段一一对应（顺序按 idx）；返回新的分段列表。
    """
    row = conn.execute("SELECT note_type FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None or row["note_type"] != "voice":
        raise ValueError("not a voice note")
    segs = conn.execute(
        "SELECT id, idx, start_s, end_s, text FROM transcript_segments WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    if len(texts) != len(segs):
        raise ValueError("texts length does not match segment count")
    for seg, text in zip(segs, texts):
        conn.execute(
            "UPDATE transcript_segments SET text = ? WHERE id = ?", (text.strip(), seg["id"])
        )
    body = " ".join(t.strip() for t in texts if t.strip())
    conn.execute(
        "UPDATE notes SET body = ?, word_count = ?, updated_at = ? WHERE id = ?",
        (
            body,
            len(body),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            note_id,
        ),
    )
    conn.commit()
    return [
        {
            "idx": seg["idx"],
            "start_s": seg["start_s"],
            "end_s": seg["end_s"],
            "text": t.strip(),
        }
        for seg, t in zip(segs, texts)
    ]

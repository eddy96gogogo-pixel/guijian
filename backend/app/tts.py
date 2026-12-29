from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .capabilities import TTSResult

TTSFn = Callable[[str, str | None], TTSResult]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def synthesize(
    conn: sqlite3.Connection,
    data_dir: Path,
    text: str,
    *,
    voice: str | None = None,
    tts_fn: TTSFn,
) -> Path:
    """合成语音并缓存：同一文本 + 音色只合成一次。返回音频文件路径。"""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    voice_key = voice or ""
    row = conn.execute(
        "SELECT file_path FROM tts_cache WHERE text_hash = ? AND voice = ?",
        (digest, voice_key),
    ).fetchone()
    if row is not None and Path(row["file_path"]).exists():
        return Path(row["file_path"])

    result = tts_fn(text, voice)
    cache_dir = data_dir / "tts"
    cache_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".wav" if result.content_type == "audio/wav" else ".bin"
    path = cache_dir / f"{digest[:32]}{suffix}"
    path.write_bytes(result.audio)
    conn.execute(
        "INSERT INTO tts_cache (text_hash, voice, file_path, created_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(text_hash, voice) DO UPDATE SET file_path = excluded.file_path",
        (digest, voice_key, str(path), _now()),
    )
    conn.commit()
    return path

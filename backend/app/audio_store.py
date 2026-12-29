from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
from pathlib import Path

from .capabilities import ModelError


class AudioToolError(ModelError):
    """转码工具缺失或执行失败。"""


def audio_dir(data_dir: Path) -> Path:
    return data_dir / "audio"


def save_audio_bytes(data_dir: Path, data: bytes, suffix: str = ".bin") -> Path:
    """把上传的原始音频按内容哈希落盘，返回路径。"""
    digest = hashlib.sha256(data).hexdigest()[:32]
    target_dir = audio_dir(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{digest}{suffix}"
    path.write_bytes(data)
    return path


def transcode_to_wav(
    src: Path,
    dst: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout: float = 120.0,
) -> Path:
    """用 ffmpeg 统一转成 16k 单声道 wav（ASR 统一输入格式）。"""
    if shutil.which(ffmpeg_bin) is None and not Path(ffmpeg_bin).exists():
        raise AudioToolError(f"ffmpeg not found: {ffmpeg_bin}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-ar",
        "16000",
        "-ac",
        "1",
        "-f",
        "wav",
        str(dst),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AudioToolError(str(exc)) from exc
    if proc.returncode != 0:
        raise AudioToolError(f"ffmpeg failed: {proc.stderr[-300:]}")
    return dst


def wav_duration_bytes(raw: bytes) -> float:
    """按 RIFF 块结构解析 wav 时长（容忍 FLLR / LIST 等额外块）；不是 wav 返回 0。"""
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return 0.0
    byte_rate: int | None = None
    data_size: int | None = None
    pos = 12
    while pos + 8 <= len(raw):
        chunk_id = raw[pos:pos + 4]
        size = int.from_bytes(raw[pos + 4:pos + 8], "little")
        if chunk_id == b"fmt " and pos + 8 + 16 <= len(raw):
            byte_rate = int.from_bytes(raw[pos + 16:pos + 20], "little")
        elif chunk_id == b"data":
            remaining = len(raw) - pos - 8
            data_size = size if 0 < size <= remaining else remaining
            break
        pos += 8 + size + (size % 2)
    if not byte_rate or not data_size:
        return 0.0
    return round(data_size / byte_rate, 2)


def wav_duration_seconds(path: Path) -> float:
    """从 wav header 读取时长；不是 wav 或读不到返回 0。"""
    try:
        return wav_duration_bytes(path.read_bytes())
    except OSError:
        return 0.0


def wav_from_pcm16(pcm: bytes, sample_rate: int = 16000) -> bytes:
    """把 16-bit 单声道 PCM 字节流包成 WAV（44 字节头 + 数据）。"""
    data_size = len(pcm)
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + data_size)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
        + b"data"
        + struct.pack("<I", data_size)
    )
    return header + pcm

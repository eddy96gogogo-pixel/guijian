import struct

import pytest

from app import audio_store
from app.audio_store import AudioToolError


def test_save_audio_bytes_is_content_addressed(tmp_path):
    p1 = audio_store.save_audio_bytes(tmp_path, b"abc", ".wav")
    p2 = audio_store.save_audio_bytes(tmp_path, b"abc", ".wav")

    assert p1 == p2
    assert p1.read_bytes() == b"abc"
    assert p1.parent == tmp_path / "audio"


def test_transcode_to_wav_uses_ffmpeg(tmp_path):
    fake = tmp_path / "fake_ffmpeg.sh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "for last; do :; done\n"
        "cp \"$3\" \"$last\"\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    src = tmp_path / "in.webm"
    src.write_bytes(b"raw-audio")
    dst = tmp_path / "out.wav"

    audio_store.transcode_to_wav(src, dst, ffmpeg_bin=str(fake))

    assert dst.read_bytes() == b"raw-audio"


def test_transcode_missing_ffmpeg_raises(tmp_path):
    with pytest.raises(AudioToolError):
        audio_store.transcode_to_wav(
            tmp_path / "a.webm", tmp_path / "b.wav", ffmpeg_bin=str(tmp_path / "nope")
        )


def test_wav_duration_seconds(tmp_path):
    header = b"RIFF" + struct.pack("<I", 36 + 32000) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16
    ) + b"data" + struct.pack("<I", 32000)
    path = tmp_path / "a.wav"
    path.write_bytes(header + b"\x00" * 32000)

    assert audio_store.wav_duration_seconds(path) == 1.0
    assert audio_store.wav_duration_seconds(tmp_path / "missing.wav") == 0.0


def test_wav_duration_with_extra_fllr_chunk(tmp_path):
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
    fllr = b"FLLR" + struct.pack("<I", 4) + b"\x00" * 4
    data = b"data" + struct.pack("<I", 32000) + b"\x00" * 32000
    body = b"WAVE" + fmt + fllr + data
    header = b"RIFF" + struct.pack("<I", len(body)) + body
    path = tmp_path / "fllr.wav"
    path.write_bytes(header)

    assert audio_store.wav_duration_seconds(path) == 1.0


def test_wav_from_pcm16_header_and_duration(tmp_path):
    pcm = b"\x00\x00" * 16000  # 1s @16k int16
    wav = audio_store.wav_from_pcm16(pcm, 16000)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    assert wav[44:] == pcm
    path = tmp_path / "x.wav"
    path.write_bytes(wav)
    assert audio_store.wav_duration_seconds(path) == 1.0

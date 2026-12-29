import math
from array import array

from app.realtime.vad import ServerVad, VadConfig


def _tone(ms: int, amp: float = 0.1, rate: int = 16000) -> bytes:
    n = int(rate * ms / 1000)
    buf = array("h", [0]) * n
    for i in range(n):
        buf[i] = int(amp * 32767 * math.sin(2 * math.pi * 440 * i / rate))
    return buf.tobytes()


def _silence(ms: int, rate: int = 16000) -> bytes:
    return b"\x00\x00" * int(rate * ms / 1000)


def test_silence_produces_no_events():
    vad = ServerVad()
    assert vad.feed(_silence(500)) == []


def test_speech_then_silence_emits_start_and_end():
    vad = ServerVad(VadConfig(silence_ms=300, min_speech_ms=200))
    events = []
    events += vad.feed(_tone(300))
    assert [e[0] for e in events] == ["speech_start"]
    events = vad.feed(_silence(400))
    assert [e[0] for e in events] == ["utterance_end"]
    pcm = events[0][1]
    assert len(pcm) >= 16000 * 2 * 0.3


def test_short_speech_is_cancelled():
    vad = ServerVad(VadConfig(silence_ms=200, min_speech_ms=200))
    events = vad.feed(_tone(40))
    assert [e[0] for e in events] == ["speech_start"]
    events = vad.feed(_silence(300))
    assert [e[0] for e in events] == ["cancel"]


def test_max_utterance_forces_end():
    vad = ServerVad(VadConfig(silence_ms=2000, min_speech_ms=100, max_utterance_ms=200))
    events = vad.feed(_tone(300))
    assert "utterance_end" in [e[0] for e in events]


def test_no_barge_in_before_user_level_learned():
    vad = ServerVad(VadConfig(silence_ms=200, min_speech_ms=100))
    events = vad.feed(_tone(400, amp=0.2))
    assert "speech_barge_in" not in [e[0] for e in events]


def test_barge_in_requires_near_field_level():
    vad = ServerVad(VadConfig(silence_ms=200, min_speech_ms=100))
    # 先学一次本人正常音量（amp 0.2 → rms ≈ 0.14）
    vad.feed(_tone(500, amp=0.2))
    vad.feed(_silence(300))  # utterance_end → 学到 user_level

    # 远处小声：amp 0.04 → rms ≈ 0.028（高于最低阈值 0.008，但远低于本人电平的 40%）
    events = vad.feed(_tone(600, amp=0.04))
    kinds = [e[0] for e in events]
    assert "speech_start" in kinds
    assert "speech_barge_in" not in kinds
    vad.feed(_silence(300))

    # 本人正常音量再说话 → 允许打断
    events = vad.feed(_tone(400, amp=0.18))
    assert "speech_barge_in" in [e[0] for e in events]

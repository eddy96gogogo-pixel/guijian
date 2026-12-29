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

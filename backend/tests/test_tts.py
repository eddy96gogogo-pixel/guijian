from app import db, tts
from app.capabilities import TTSResult


def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    return conn


def test_synthesize_writes_and_caches(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append((text, voice))
        return TTSResult(audio=b"RIFF", content_type="audio/wav")

    p1 = tts.synthesize(conn, tmp_path, "今日简报", tts_fn=fake_tts)
    p2 = tts.synthesize(conn, tmp_path, "今日简报", tts_fn=fake_tts)

    assert p1 == p2
    assert p1.read_bytes() == b"RIFF"
    assert len(calls) == 1


def test_synthesize_different_voice_refetches(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append(voice)
        return TTSResult(audio=b"x", content_type="audio/wav")

    tts.synthesize(conn, tmp_path, "你好", voice="a", tts_fn=fake_tts)
    tts.synthesize(conn, tmp_path, "你好", voice="b", tts_fn=fake_tts)

    assert calls == ["a", "b"]


def test_synthesize_regenerates_when_file_missing(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append(text)
        return TTSResult(audio=b"x", content_type="audio/wav")

    path = tts.synthesize(conn, tmp_path, "你好", tts_fn=fake_tts)
    path.unlink()
    tts.synthesize(conn, tmp_path, "你好", tts_fn=fake_tts)

    assert len(calls) == 2

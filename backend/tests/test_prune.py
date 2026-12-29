from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db, voice_notes
from app.capabilities import ASRResult, ASRSegment
from app.prune import prune_expired_audio


def _conn(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.commit()
    return conn


def test_prune_expired_audio_keeps_transcript(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn,
        tmp_path,
        audio_bytes=b"raw",
        filename="a.wav",
        result=ASRResult(segments=[ASRSegment(0, 1, "一句话")], text="一句话"),
    )
    future = datetime.now(timezone.utc) + timedelta(days=91)

    removed = prune_expired_audio(conn, now=future)

    assert removed == 1
    asset = conn.execute("SELECT file_path FROM audio_assets WHERE note_id = ?", (note.note_id,)).fetchone()
    assert asset["file_path"] == ""
    assert not Path(note.audio_path).exists()
    segs = voice_notes.get_transcript(conn, note.note_id)
    assert segs[0]["text"] == "一句话"


def test_prune_keeps_unexpired_audio(tmp_path):
    conn = _conn(tmp_path)
    voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"raw", filename="a.wav",
        result=ASRResult(segments=[ASRSegment(0, 1, "x")], text="x"),
    )

    assert prune_expired_audio(conn) == 0

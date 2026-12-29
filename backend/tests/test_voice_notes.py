from app import db, voice_notes
from app.capabilities import ASRResult, ASRSegment


def _conn(tmp_path):
    conn = db.connect(tmp_path / "v.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.commit()
    return conn


def _result():
    return ASRResult(
        segments=[
            ASRSegment(0.0, 4.0, "就是下周要上线嘛"),
            ASRSegment(4.0, 12.5, "支付回调重试还没验证"),
        ],
        text="就是下周要上线嘛 支付回调重试还没验证",
    )


def test_create_voice_note_writes_note_audio_segments(tmp_path):
    conn = _conn(tmp_path)

    note = voice_notes.create_voice_note(
        conn,
        tmp_path,
        audio_bytes=b"raw-audio",
        filename="上线风险.m4a",
        result=_result(),
        duration_s=12.5,
    )

    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note.note_id,)).fetchone()
    assert row["title"] == "上线风险"
    assert row["note_type"] == "voice"
    assert "支付回调" in row["body"]

    asset = conn.execute("SELECT * FROM audio_assets WHERE id = ?", (note.audio_id,)).fetchone()
    assert asset["duration_s"] == 12.5
    assert asset["expires_at"] is not None
    assert asset["file_path"] == note.audio_path

    segs = voice_notes.get_transcript(conn, note.note_id)
    assert [s["text"] for s in segs] == ["就是下周要上线嘛", "支付回调重试还没验证"]
    assert segs[1]["start_s"] == 4.0


def test_get_transcript_returns_none_for_markdown(tmp_path):
    conn = _conn(tmp_path)
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, note_type,
               word_count, file_mtime, updated_at)
           VALUES (9, 1, 'a.md', 'h', 'MD', 'markdown', 0, 0, 'now')"""
    )
    assert voice_notes.get_transcript(conn, 9) is None


def test_get_audio_asset(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"x", filename="a.wav", result=_result()
    )
    asset = voice_notes.get_audio_asset(conn, note.note_id)
    assert asset["original_name"] == "a.wav"


def test_same_audio_twice_creates_two_notes(tmp_path):
    conn = _conn(tmp_path)
    n1 = voice_notes.create_voice_note(conn, tmp_path, audio_bytes=b"same", filename="a.wav", result=_result())
    n2 = voice_notes.create_voice_note(conn, tmp_path, audio_bytes=b"same", filename="a.wav", result=_result())
    assert n1.note_id != n2.note_id
    assert conn.execute("SELECT COUNT(*) AS c FROM notes WHERE note_type='voice'").fetchone()["c"] == 2


def test_update_transcript_updates_text_and_body(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"a", filename="a.wav", result=_result()
    )
    segs = voice_notes.update_transcript(
        conn, note.note_id, ["就是下周要上线嘛", "支付回调重试已修复"]
    )
    assert [s["text"] for s in segs] == ["就是下周要上线嘛", "支付回调重试已修复"]
    got = voice_notes.get_transcript(conn, note.note_id)
    assert got[1]["text"] == "支付回调重试已修复"
    body = conn.execute("SELECT body FROM notes WHERE id = ?", (note.note_id,)).fetchone()["body"]
    assert "支付回调重试已修复" in body


def test_update_transcript_rejects_wrong_length_and_non_voice(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"a", filename="a.wav", result=_result()
    )
    import pytest

    with pytest.raises(ValueError):
        voice_notes.update_transcript(conn, note.note_id, ["only one"])
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, note_type,
               word_count, file_mtime, updated_at)
           VALUES (99, 1, 'm.md', 'h', 'MD', 'markdown', 0, 0, 'now')"""
    )
    with pytest.raises(ValueError):
        voice_notes.update_transcript(conn, 99, ["x"])

import pytest

from app import asr, db
from app.capabilities import ASRResult, ASRSegment


def _conn(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, note_type,
               word_count, file_mtime, updated_at)
           VALUES (1, 1, 'v.md', 'h', '语音笔记', 'voice', 0, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_save_segments_and_list(tmp_path):
    conn = _conn(tmp_path)
    result = ASRResult(
        segments=[
            ASRSegment(0.0, 4.0, "就是下周要上线嘛"),
            ASRSegment(4.0, 12.5, "支付回调重试还没验证"),
        ],
        text="就是下周要上线嘛支付回调重试还没验证",
    )

    count = asr.save_segments(conn, 1, None, result)

    assert count == 2
    segs = asr.list_segments(conn, 1)
    assert [(s["start_s"], s["end_s"]) for s in segs] == [(0.0, 4.0), (4.0, 12.5)]
    assert segs[1]["text"] == "支付回调重试还没验证"


def test_save_segments_replaces_old(tmp_path):
    conn = _conn(tmp_path)
    asr.save_segments(conn, 1, None, ASRResult(segments=[ASRSegment(0, 1, "旧")], text="旧"))
    asr.save_segments(conn, 1, None, ASRResult(segments=[ASRSegment(0, 1, "新")], text="新"))

    assert len(asr.list_segments(conn, 1)) == 1
    assert asr.list_segments(conn, 1)[0]["text"] == "新"


def test_transcribe_validates_input():
    result = asr.transcribe(
        b"audio",
        filename="a.wav",
        asr_fn=lambda data, name: ASRResult(segments=[], text="你好"),
    )
    assert result.text == "你好"

    with pytest.raises(ValueError):
        asr.transcribe(b"", filename="a.wav", asr_fn=lambda d, n: result)

    with pytest.raises(ValueError):
        asr.transcribe(
            b"audio",
            filename="a.wav",
            asr_fn=lambda d, n: ASRResult(segments=[], text=""),
        )


def test_segment_text_at_highlights_playback():
    segments = [
        {"idx": 0, "start_s": 0.0, "end_s": 4.0, "text": "一"},
        {"idx": 1, "start_s": 4.0, "end_s": 12.5, "text": "二"},
    ]
    assert asr.segment_text_at(segments, 1.2)["idx"] == 0
    assert asr.segment_text_at(segments, 4.0)["idx"] == 1
    assert asr.segment_text_at(segments, 99.0) is None

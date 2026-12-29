import json

import pytest

from app import db, deep_organize


def _conn(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', '上线计划', '支付回调重试还没验证，周五前确认灰度名单。', 20, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_build_messages_contains_title_and_body(tmp_path):
    msgs = deep_organize.build_messages("标题A", "正文B")
    assert msgs[0]["role"] == "system"
    assert "JSON" in msgs[0]["content"]
    assert "标题A" in msgs[1]["content"] and "正文B" in msgs[1]["content"]


def test_organize_note_deep_saves_derived_and_todos(tmp_path):
    conn = _conn(tmp_path)
    payload = {
        "summary": "上线前要验证支付回调",
        "bullets": ["支付回调未验证", "灰度名单待确认"],
        "tags": ["上线", "风险"],
        "todos": [{"text": "验证支付回调重试", "due": "明天"}],
    }

    result = deep_organize.organize_note_deep(
        conn, 1, lambda msgs: json.dumps(payload, ensure_ascii=False), model_name="test-llm"
    )

    assert result.summary == "上线前要验证支付回调"
    derived = conn.execute("SELECT * FROM note_derived WHERE note_id = 1").fetchone()
    assert derived["summary"] == "上线前要验证支付回调"
    assert json.loads(derived["tags_json"]) == ["上线", "风险"]
    todos = conn.execute("SELECT text, due FROM todos WHERE note_id = 1").fetchall()
    assert [(t["text"], t["due"]) for t in todos] == [("验证支付回调重试", "明天")]
    assert conn.execute("SELECT deep_status FROM notes WHERE id = 1").fetchone()["deep_status"] == "done"


def test_organize_note_deep_marks_failed_on_bad_json(tmp_path):
    conn = _conn(tmp_path)

    with pytest.raises(Exception):
        deep_organize.organize_note_deep(conn, 1, lambda msgs: "不是 JSON")

    assert conn.execute("SELECT deep_status FROM notes WHERE id = 1").fetchone()["deep_status"] == "failed"


def test_organize_note_deep_missing_note_raises(tmp_path):
    conn = _conn(tmp_path)
    with pytest.raises(ValueError):
        deep_organize.organize_note_deep(conn, 999, lambda msgs: "{}")

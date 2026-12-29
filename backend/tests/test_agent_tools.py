import pytest

from app import db, indexing, repo
from app.agents import tools
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_search_notes_returns_title_and_snippet(tmp_path):
    conn = _conn(tmp_path)
    hits = tools.search_notes(conn, "支付回调")
    assert len(hits) == 1
    assert hits[0]["title"] == "上线计划"
    assert "支付回调" in hits[0]["snippet"]


def test_read_note_and_missing(tmp_path):
    conn = _conn(tmp_path)
    note_id = conn.execute("SELECT id FROM notes LIMIT 1").fetchone()["id"]
    note = tools.read_note(conn, note_id)
    assert note["title"] == "上线计划"
    assert note["summary"] is None
    assert tools.read_note(conn, 9999) is None


def test_list_todos_and_transcript(tmp_path):
    conn = _conn(tmp_path)
    note_id = conn.execute("SELECT id FROM notes LIMIT 1").fetchone()["id"]
    conn.execute("INSERT INTO todos (note_id, text, due) VALUES (?, '验证重试', '明天')", (note_id,))
    conn.commit()
    assert tools.list_todos(conn)[0]["text"] == "验证重试"
    assert tools.get_transcript(conn, note_id) == []


def test_execute_dispatch_and_errors(tmp_path):
    conn = _conn(tmp_path)
    assert tools.execute(conn, "list_todos") == []
    with pytest.raises(ValueError):
        tools.execute(conn, "nope")
    with pytest.raises(ValueError):
        tools.execute(conn, "read_note", {"bad": 1})


def test_describe_tools_mentions_all_names():
    desc = tools.describe_tools()
    for name in ("search_notes", "read_note", "get_transcript", "list_todos"):
        assert name in desc

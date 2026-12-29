import pytest

from app import db
from app.agents import drafts


def _conn(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, updated_at)
           VALUES (7, 1, 'tech.md', 'h', '技术笔记', '正文', 10, 0, 'now')"""
    )
    conn.execute(
        """INSERT INTO review_findings (id, note_id, kind, severity, title, created_at)
           VALUES (3, 7, 'missing', 'medium', '缺少索引原理', 'now')"""
    )
    conn.commit()
    return conn


def test_create_and_list_draft(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(
        conn, title="索引原理", body="## 索引\n正文", tags=["数据库"],
        source_finding_id=3, source_note_id=7,
    )
    items = drafts.list_drafts(conn)
    assert items[0]["id"] == draft_id
    assert items[0]["status"] == "draft"
    assert items[0]["tags"] == ["数据库"]


def test_accept_draft_inserts_generated_note_without_touching_source(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(
        conn, title="索引原理", body="## 索引\n正文", tags=["数据库"],
        source_finding_id=3, source_note_id=7,
    )

    note_id = drafts.accept_draft(conn, draft_id)

    note = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    assert note["note_type"] == "generated"
    assert note["title"] == "索引原理"
    assert note["rel_path"].startswith("generated/")

    link = conn.execute(
        "SELECT * FROM note_links WHERE note_id = ? AND target_note_id = 7", (note_id,)
    ).fetchone()
    assert link is not None

    assert conn.execute("SELECT status FROM drafts WHERE id = ?", (draft_id,)).fetchone()["status"] == "accepted"
    assert conn.execute("SELECT status FROM review_findings WHERE id = 3").fetchone()["status"] == "drafted"
    src = conn.execute("SELECT body, note_type FROM notes WHERE id = 7").fetchone()
    assert src["body"] == "正文" and src["note_type"] == "markdown"


def test_reject_draft_ignores_finding(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="T", body="B", source_finding_id=3, source_note_id=7)

    drafts.reject_draft(conn, draft_id)

    assert conn.execute("SELECT status FROM drafts WHERE id = ?", (draft_id,)).fetchone()["status"] == "rejected"
    assert conn.execute("SELECT status FROM review_findings WHERE id = 3").fetchone()["status"] == "ignored"


def test_accept_draft_twice_raises(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="T", body="B", source_note_id=7)
    drafts.accept_draft(conn, draft_id)
    with pytest.raises(ValueError):
        drafts.accept_draft(conn, draft_id)


def test_update_draft_only_when_draft(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="旧", body="旧")
    drafts.update_draft(conn, draft_id, title="新", body="新正文")
    assert drafts.get_draft(conn, draft_id)["title"] == "新"
    drafts.accept_draft(conn, draft_id)
    with pytest.raises(ValueError):
        drafts.update_draft(conn, draft_id, title="再改")

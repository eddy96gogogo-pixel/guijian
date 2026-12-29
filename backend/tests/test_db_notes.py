from app import db


def test_notes_migration_creates_tables(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    applied = db.run_migrations(conn)

    assert "002_notes.sql" in applied
    tables = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"sources", "notes", "links", "chunks"} <= tables


def test_notes_unique_source_path(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (path) VALUES ('/a')")
    try:
        conn.execute("INSERT INTO sources (path) VALUES ('/a')")
        raised = False
    except Exception:
        raised = True
    assert raised


def test_chunks_cascade_delete(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/a')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', 't', 1, 0, 'now')"""
    )
    conn.execute(
        "INSERT INTO chunks (note_id, idx, text, char_start, char_end) VALUES (1, 0, 'x', 0, 1)"
    )
    conn.execute("DELETE FROM notes WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) AS c FROM chunks").fetchone()["c"] == 0

from app import db, indexing, repo
from app.markdown.sync import sync_source


def _conn_with_note(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n## 风险\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]
    return conn, note_id


def test_index_note_fts_writes_chunks(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)

    count = indexing.index_note_fts(conn, note_id)
    conn.commit()

    assert count == 2
    hits = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", ('"支付回调"',)
    ).fetchall()
    assert len(hits) == 1


def test_reindex_replaces_old_entries(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)
    indexing.index_note_fts(conn, note_id)
    indexing.index_note_fts(conn, note_id)
    conn.commit()

    total = conn.execute("SELECT COUNT(*) AS c FROM chunks_fts").fetchone()["c"]
    assert total == 2


def test_rebuild_all_fts(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)

    count = indexing.rebuild_all_fts(conn)
    hits = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", ('"支付回调"',)
    ).fetchall()

    assert count == 2
    assert len(hits) >= 1

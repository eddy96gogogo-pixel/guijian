from app import db, organize, repo
from app.markdown.sync import sync_source


def _setup(tmp_path):
    conn = db.connect(tmp_path / "o.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n见 [[发布复盘]]。", encoding="utf-8")
    (vault / "b.md").write_text("# 发布复盘\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    return conn, vault


def test_fast_organize_indexes_and_resolves_links(tmp_path):
    conn, _ = _setup(tmp_path)

    result = organize.fast_organize(conn)

    assert result.notes_indexed == 2
    assert result.chunks_indexed == 2
    assert result.links_resolved == 1
    rows = conn.execute("SELECT note_id, target_note_id FROM note_links").fetchall()
    assert len(rows) == 1
    assert conn.execute("SELECT COUNT(*) AS c FROM notes WHERE indexed_at IS NULL").fetchone()["c"] == 0


def test_fast_organize_embeds_with_injected_fn(tmp_path):
    conn, _ = _setup(tmp_path)
    calls = []

    def fake_embed(text):
        calls.append(text)
        return [0.5, 0.5]

    result = organize.fast_organize(conn, embed_fn=fake_embed, embedding_model="m1")

    assert result.chunks_embedded == 2
    assert len(calls) == 2
    assert conn.execute("SELECT COUNT(*) AS c FROM chunk_vectors WHERE model='m1'").fetchone()["c"] == 2


def test_fast_organize_skips_already_indexed(tmp_path):
    conn, _ = _setup(tmp_path)
    organize.fast_organize(conn)

    result = organize.fast_organize(conn)

    assert result.notes_indexed == 0


def test_embed_note_chunks_reembeds_when_model_changes(tmp_path):
    conn, _ = _setup(tmp_path)
    organize.fast_organize(conn, embed_fn=lambda t: [1.0], embedding_model="m1")
    note_id = conn.execute("SELECT id FROM notes ORDER BY id LIMIT 1").fetchone()["id"]

    count = organize.embed_note_chunks(conn, note_id, lambda t: [2.0], "m2")

    assert count == 1
    row = conn.execute(
        "SELECT model FROM chunk_vectors WHERE chunk_id IN (SELECT id FROM chunks WHERE note_id=?)",
        (note_id,),
    ).fetchone()
    assert row["model"] == "m2"


def test_fast_organize_force_reindexes_all(tmp_path):
    conn, _ = _setup(tmp_path)
    organize.fast_organize(conn)
    result = organize.fast_organize(conn, force=True, embed_fn=lambda t: [0.1, 0.2], embedding_model="m1")
    assert result.notes_indexed == 2
    assert result.chunks_embedded == 2

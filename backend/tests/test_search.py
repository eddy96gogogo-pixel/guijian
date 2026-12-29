from app import db, indexing, repo, search
from app.markdown.sync import sync_source


def _conn(tmp_path, texts):
    conn = db.connect(tmp_path / "s.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    for i, (title, body) in enumerate(texts):
        (vault / f"n{i}.md").write_text(f"# {title}\n\n{body}", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_keyword_search_hits_chinese_query(tmp_path):
    conn = _conn(
        tmp_path,
        [("风险", "支付回调重试还没验证"), ("其他", "今天天气不错")],
    )
    hits = search.keyword_search(conn, "支付回调")
    assert len(hits) == 1
    assert "支付回调" in hits[0].snippet


def test_keyword_search_short_query_falls_back_to_like(tmp_path):
    conn = _conn(tmp_path, [("风险", "支付回调重试还没验证")])
    hits = search.keyword_search(conn, "风险")
    assert len(hits) >= 1


def test_keyword_search_empty_returns_empty(tmp_path):
    conn = _conn(tmp_path, [("风险", "内容")])
    assert search.keyword_search(conn, "  ") == []


def test_vector_search_ranks_by_cosine(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试"), ("B", "今天天气不错")])
    chunks = conn.execute("SELECT id FROM chunks ORDER BY id").fetchall()
    search.save_chunk_vector(conn, chunks[0]["id"], "m", [1.0, 0.0])
    search.save_chunk_vector(conn, chunks[1]["id"], "m", [0.0, 1.0])
    conn.commit()

    hits = search.vector_search(conn, [0.9, 0.1], limit=2)

    assert hits[0].chunk_id == chunks[0]["id"]


def test_hybrid_search_fuses_both_legs(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试"), ("B", "支付相关说明")])
    chunks = conn.execute("SELECT id, note_id FROM chunks ORDER BY id").fetchall()
    search.save_chunk_vector(conn, chunks[0]["id"], "m", [1.0, 0.0])
    search.save_chunk_vector(conn, chunks[1]["id"], "m", [0.7, 0.7])
    conn.commit()

    def fake_embed(text):
        return [1.0, 0.0]

    hits = search.hybrid_search(conn, "支付", fake_embed, limit=5)
    assert len(hits) == 2
    assert hits[0].chunk_id == chunks[0]["id"]


def test_hybrid_search_survives_embed_failure(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试")])

    def broken_embed(text):
        raise RuntimeError("embedding model down")

    hits = search.hybrid_search(conn, "支付回调", broken_embed, limit=5)
    assert len(hits) == 1

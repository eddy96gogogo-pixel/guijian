import json

from app import db, indexing, repo
from app.agents import reviewer
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "r.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tech.md").write_text(
        "# Redis 缓存\n\n```go\nfunc Get() {}\n```\n\n使用 Redis 做缓存，缓存永不失效。",
        encoding="utf-8",
    )
    (vault / "ref.md").write_text(
        "# 缓存实践\n\nRedis 缓存需要设置过期时间，并处理缓存穿透问题。",
        encoding="utf-8",
    )
    (vault / "life.md").write_text("# 生活\n\n今天天气不错。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def _ids(conn):
    rows = conn.execute("SELECT id, title FROM notes").fetchall()
    return {r["title"]: r["id"] for r in rows}


def test_is_tech_note_rules(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    assert reviewer.is_tech_note(conn, ids["Redis 缓存"]) is True
    assert reviewer.is_tech_note(conn, ids["生活"]) is False
    reviewer.mark_tech_note(conn, ids["生活"], True)
    assert reviewer.is_tech_note(conn, ids["生活"]) is True


def test_review_retrieves_related_notes_and_marks_needs_review(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    tech_id = ids["Redis 缓存"]

    def chat(msgs):
        assert "缓存实践" in msgs[1]["content"] or "过期时间" in msgs[1]["content"]
        return json.dumps(
            {
                "findings": [
                    {
                        "kind": "error",
                        "severity": "high",
                        "title": "缓存永不失效是错误结论",
                        "detail": "应设置过期时间",
                        "suggestion": "改为设置 TTL",
                        "evidence_note_ids": [ids["缓存实践"]],
                    },
                    {
                        "kind": "missing",
                        "severity": "medium",
                        "title": "缺少缓存穿透说明",
                        "detail": "未提到穿透",
                        "suggestion": "补充布隆过滤器",
                        "evidence_note_ids": [],
                    },
                ]
            },
            ensure_ascii=False,
        )

    state = reviewer.review_note(conn, tech_id, chat)

    assert state["related"]
    assert len(state["findings"]) == 2
    rows = conn.execute(
        "SELECT kind, needs_review, evidence_json FROM review_findings WHERE note_id = ? ORDER BY id",
        (tech_id,),
    ).fetchall()
    assert [(r["kind"], r["needs_review"]) for r in rows] == [("error", 0), ("missing", 1)]
    evidence = json.loads(rows[0]["evidence_json"])
    assert evidence[0]["note_id"] == ids["缓存实践"]


def test_review_filters_invalid_kind_and_bad_json(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    state = reviewer.review_note(
        conn,
        ids["Redis 缓存"],
        lambda msgs: json.dumps({"findings": [{"kind": "weird", "severity": "low", "title": "x"}]}),
    )
    assert state["findings"] == []

    state = reviewer.review_note(conn, ids["Redis 缓存"], lambda msgs: "oops")
    assert state.get("error")


def test_extract_concepts_returns_terms(tmp_path):
    concepts = reviewer.extract_concepts("Redis 缓存", "Redis 缓存需要过期时间，还要处理缓存穿透。")
    assert "Redis" in concepts

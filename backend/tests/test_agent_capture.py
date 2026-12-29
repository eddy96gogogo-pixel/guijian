import json

from app import db, indexing, repo
from app.agents.capture import run_capture
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "c.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "old.md").write_text("# 11 月发布复盘\n\n支付回调重试只测了成功路径。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    conn.commit()
    return conn


def _fake_chat(messages):
    return json.dumps(
        {
            "title": "上线前的风险",
            "summary": "上线前有两个风险要确认",
            "bullets": ["支付回调未验证", "灰度名单未定"],
            "tags": ["上线", "风险"],
            "todos": [{"text": "验证支付回调重试", "due": "明天"}],
        },
        ensure_ascii=False,
    )


def test_capture_graph_saves_note_derived_todos(tmp_path):
    conn = _conn(tmp_path)

    state = run_capture(conn, "下周要上线，支付回调重试还没验证，灰度名单也没定", _fake_chat)

    assert not state.get("error")
    assert state["saved_note_id"] > 0
    row = conn.execute("SELECT title, note_type FROM notes WHERE id = ?", (state["saved_note_id"],)).fetchone()
    assert row["title"] == "上线前的风险"
    assert row["note_type"] == "capture"

    derived = conn.execute("SELECT * FROM note_derived WHERE note_id = ?", (state["saved_note_id"],)).fetchone()
    assert derived["summary"] == "上线前有两个风险要确认"
    assert json.loads(derived["tags_json"]) == ["上线", "风险"]

    todos = conn.execute("SELECT text, due FROM todos WHERE note_id = ?", (state["saved_note_id"],)).fetchall()
    assert [(t["text"], t["due"]) for t in todos] == [("验证支付回调重试", "明天")]


def test_capture_graph_links_related_notes(tmp_path):
    conn = _conn(tmp_path)
    state = run_capture(conn, "支付回调重试只测了成功路径，这次要补上", _fake_chat)
    assert state["related"]
    assert any("支付回调" in r["snippet"] for r in state["related"])


def test_capture_graph_reports_error_on_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = run_capture(conn, "随便说说", lambda msgs: "not json")
    assert state.get("error")
    assert "saved_note_id" not in state


def test_capture_graph_handles_code_fenced_json(tmp_path):
    conn = _conn(tmp_path)

    def chat(msgs):
        return "```json\n" + json.dumps({"title": "T", "summary": "S"}) + "\n```"

    state = run_capture(conn, "内容", chat)
    assert state["saved_note_id"] > 0

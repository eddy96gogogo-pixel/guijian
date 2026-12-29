import json

from app import db, indexing, repo
from app.agents.query import answer_question
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "q.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证，灰度名单周五前定。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_query_agent_calls_tool_then_answers(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({"action": "tool", "tool": "search_notes", "args": {"query": "支付回调"}})
        return json.dumps(
            {
                "action": "answer",
                "answer": "支付回调重试还没验证。",
                "citations": [{"note_id": 1, "time": None}],
            },
            ensure_ascii=False,
        )

    state = answer_question(conn, "支付回调最近怎么样？", chat)

    assert state["answer"] == "支付回调重试还没验证。"
    assert state["citations"] == [{"note_id": 1, "time": None}]
    assert len(state["tool_trace"]) == 1
    assert "支付回调" in state["tool_trace"][0]["result"]


def test_query_agent_respects_max_iterations(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        return json.dumps({"action": "tool", "tool": "list_todos", "args": {}})

    state = answer_question(conn, "一直查", chat)

    assert calls["n"] == 5
    assert "未能在限定步数内得出结论" in state["answer"]


def test_query_agent_handles_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = answer_question(conn, "q", lambda msgs: "oops")
    assert state.get("error")


def test_query_agent_handles_tool_error(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({"action": "tool", "tool": "nope", "args": {}})
        return json.dumps({"action": "answer", "answer": "查不到", "citations": []})

    state = answer_question(conn, "q", chat)
    assert "unknown tool" in state["tool_trace"][0]["result"]
    assert state["answer"] == "查不到"

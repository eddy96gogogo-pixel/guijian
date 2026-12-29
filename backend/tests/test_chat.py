import json

from app import db, indexing, repo
from app.agents import chat
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "c.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_conversation_crud_and_messages(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn, "技术讨论")
    assert chat.list_conversations(conn)[0]["title"] == "技术讨论"
    chat.append_message(conn, cid, "user", "你好")
    chat.append_message(conn, cid, "assistant", "你好，有什么可以帮你？", [{"note_id": 1}])
    msgs = chat.list_messages(conn, cid)
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["citations"] == [{"note_id": 1}]
    assert chat.delete_conversation(conn, cid) is True


def test_free_mode_answers_without_tools(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    calls = []

    def fake(msgs):
        calls.append(msgs)
        return "直接回答"

    res = chat.answer_in_conversation(conn, cid, "什么是缓存穿透？", fake, mode="free")
    assert res["answer"] == "直接回答"
    assert res["tool_trace"] == []
    assert len(calls) == 1


def test_notes_mode_runs_tool_then_answers_and_persists(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    seq = {"n": 0}

    def fake(msgs):
        seq["n"] += 1
        if seq["n"] == 1:
            return json.dumps({"action": "tool", "tool": "search_notes", "args": {"query": "支付回调"}})
        return json.dumps(
            {"action": "answer", "answer": "支付回调还没验证。", "citations": [{"note_id": 1}]},
            ensure_ascii=False,
        )

    res = chat.answer_in_conversation(conn, cid, "支付回调怎么样？", fake, mode="notes")

    assert res["answer"] == "支付回调还没验证。"
    assert res["citations"] == [{"note_id": 1}]
    assert len(res["tool_trace"]) == 1
    msgs = chat.list_messages(conn, cid)
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-1]["content"] == "支付回调还没验证。"


def test_stream_answer_yields_full_text(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    text = "".join(chat.stream_answer(conn, cid, "随便聊聊", lambda msgs: "你好世界", mode="free"))
    assert text == "你好世界"


def test_notes_mode_bad_json_is_safe(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    res = chat.answer_in_conversation(conn, cid, "q", lambda msgs: "oops", mode="notes")
    assert "解析" in res["answer"]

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


def test_notes_mode_bad_json_falls_back_to_raw_answer(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    res = chat.answer_in_conversation(conn, cid, "q", lambda msgs: "C++ 是一种编程语言", mode="notes")
    assert res["answer"] == "C++ 是一种编程语言"
    # 失败也要落库 assistant 消息（避免历史出现连续 user 消息）
    msgs = chat.list_messages(conn, cid)
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[-1]["content"] == "C++ 是一种编程语言"


def test_notes_mode_extracts_json_after_prose(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    raw = 'C++ 是一种语言。\n\n{"action": "answer", "answer": "C++ 是通用编程语言", "citations": []}'
    res = chat.answer_in_conversation(conn, cid, "C++?", lambda msgs: raw, mode="notes")
    assert res["answer"] == "C++ 是通用编程语言"
    assert chat.list_messages(conn, cid)[-1]["content"] == "C++ 是通用编程语言"


def test_notes_mode_requests_json_mode(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    seen = []

    def fake(msgs, *, json_mode=False):
        seen.append(json_mode)
        return json.dumps({"action": "answer", "answer": "ok", "citations": []})

    chat.answer_in_conversation(conn, cid, "q", fake, mode="notes")
    assert seen == [True]


def test_history_normalizes_consecutive_user_messages(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    chat.append_message(conn, cid, "user", "第一句")
    chat.append_message(conn, cid, "user", "第二句")
    chat.append_message(conn, cid, "assistant", "（模型输出无法解析：x）")
    chat.append_message(conn, cid, "assistant", "正常回答")

    hist = chat._history(conn, cid)

    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert hist[0]["content"] == "第一句\n第二句"
    assert hist[1]["content"] == "正常回答"


def test_json_mode_falls_back_when_provider_rejects(tmp_path):
    from app.capabilities import ModelError

    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    calls = []

    def fake(msgs, *, json_mode=False):
        calls.append(json_mode)
        if json_mode:
            raise ModelError("HTTP 400: response_format not supported")
        return '{"action": "answer", "answer": "plain ok", "citations": []}'

    res = chat.answer_in_conversation(conn, cid, "q", fake, mode="notes")
    assert res["answer"] == "plain ok"
    assert calls == [True, False]

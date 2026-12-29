import json

import pytest

from app import db
from app.agents import store as agent_store
from app.agents.approvals import propose


@pytest.fixture
def agent_client(client):
    client.app.state.chat_fn = lambda msgs: json.dumps(
        {"action": "answer", "answer": "示例回答", "citations": []}
    )
    return client


def test_ask_requires_chat_fn(client):
    assert client.post("/api/ask", json={"question": "q"}).status_code == 503


def test_ask_returns_answer(agent_client):
    r = agent_client.post("/api/ask", json={"question": "我上周说了什么？"})
    assert r.status_code == 200
    assert r.json()["answer"] == "示例回答"


def test_capture_endpoint_creates_note(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"title": "临时笔记", "summary": "一句话", "bullets": [], "tags": [], "todos": []},
        ensure_ascii=False,
    )
    r = agent_client.post("/api/capture", json={"text": "随手记一句"})
    assert r.status_code == 200
    assert r.json()["note_id"] > 0


def test_topics_rebuild_and_list(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"title": "上线计划", "summary": "s", "bullets": [], "tags": [], "todos": []},
        ensure_ascii=False,
    )
    note_id = agent_client.post("/api/capture", json={"text": "上线前要验证支付回调"}).json()["note_id"]
    agent_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"topics": [{"name": "上线", "summary": "上线准备", "note_ids": [note_id]}]},
        ensure_ascii=False,
    )
    assert agent_client.post("/api/topics/rebuild").status_code == 200
    topics = agent_client.get("/api/topics").json()
    assert topics[0]["name"] == "上线"
    assert topics[0]["note_ids"] == [note_id]


def test_briefs_endpoints(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: "今日简报内容"
    assert agent_client.post("/api/briefs/daily").json()["brief"] == "今日简报内容"
    assert agent_client.get("/api/briefs/daily").json()["content"] == "今日简报内容"
    assert agent_client.get("/api/briefs/weekly").status_code == 404


def test_approvals_endpoints(client):
    conn = db.connect(client.app.state.settings.db_path)
    approval_id = propose(conn, "create_topic", {"name": "主题A", "note_ids": [1]})
    conn.close()

    pending = client.get("/api/approvals?status=pending").json()
    assert pending[0]["id"] == approval_id

    r = client.post(f"/api/approvals/{approval_id}/decide", json={"approve": True})
    assert r.status_code == 200
    assert r.json()["status"] == "approved"

    conn = db.connect(client.app.state.settings.db_path)
    assert agent_store.list_topics(conn)[0]["name"] == "主题A"
    conn.close()

    assert client.post(f"/api/approvals/{approval_id}/decide", json={"approve": True}).status_code == 400

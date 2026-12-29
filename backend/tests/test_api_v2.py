import json

import pytest


@pytest.fixture
def v2_client(client):
    client.app.state.chat_fn = lambda msgs: json.dumps(
        {"action": "answer", "answer": "示例回答", "citations": []}
    )
    return client


def _seed_note(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tech.md").write_text(
        "# Redis 缓存\n\n```go\nfunc Get() {}\n```\n\n缓存永不失效。", encoding="utf-8"
    )
    client.post("/api/sources", json={"path": str(vault)})
    client.post("/api/organize/fast", json={})
    notes = client.get("/api/notes").json()
    return notes[0]["id"]


def test_review_and_findings_endpoints(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "error", "severity": "high", "title": "结论错误",
                       "detail": "d", "suggestion": "s", "evidence_note_ids": []}]},
        ensure_ascii=False,
    )

    r = v2_client.post(f"/api/notes/{note_id}/review")
    assert r.status_code == 200
    findings = r.json()["findings"]
    assert len(findings) == 1
    assert findings[0]["needs_review"] == 1

    got = v2_client.get(f"/api/notes/{note_id}/findings").json()
    assert got[0]["title"] == "结论错误"


def test_finding_status_patch(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "low", "title": "缺 X"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]

    assert v2_client.patch(f"/api/findings/{fid}", json={"status": "ignored"}).status_code == 200
    assert v2_client.patch(f"/api/findings/{fid}", json={"status": "bogus"}).status_code == 400


def test_draft_from_finding_and_accept_flow(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "medium", "title": "缺过期时间"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]

    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"title": "Redis 过期时间", "body": "## 为什么\n防止内存泄漏", "tags": ["redis"]},
        ensure_ascii=False,
    )
    draft_id = v2_client.post(f"/api/findings/{fid}/draft", json={"requirements": "写简洁"}).json()["draft_id"]

    drafts_list = v2_client.get("/api/drafts").json()
    assert drafts_list[0]["title"] == "Redis 过期时间"
    assert all(n["note_type"] != "generated" for n in v2_client.get("/api/notes").json())

    assert v2_client.post(f"/api/drafts/{draft_id}/accept").status_code == 200
    generated = [n for n in v2_client.get("/api/notes").json() if n["note_type"] == "generated"]
    assert len(generated) == 1
    assert generated[0]["title"] == "Redis 过期时间"
    assert v2_client.post(f"/api/drafts/{draft_id}/accept").status_code == 400


def test_reject_draft_endpoint(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "low", "title": "缺 X"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]
    v2_client.app.state.chat_fn = lambda msgs: json.dumps({"title": "T", "body": "B"})
    draft_id = v2_client.post(f"/api/findings/{fid}/draft", json={}).json()["draft_id"]

    assert v2_client.post(f"/api/drafts/{draft_id}/reject").status_code == 200
    assert v2_client.get("/api/drafts").json() == []


def test_tech_mark_endpoint(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    assert v2_client.post(f"/api/notes/{note_id}/tech-mark", json={"is_tech": True}).status_code == 200


def test_conversation_endpoints_and_stream(v2_client):
    cid = v2_client.post("/api/conversations", json={"title": "技术讨论"}).json()["id"]
    assert v2_client.get("/api/conversations").json()[0]["title"] == "技术讨论"

    r = v2_client.post(f"/api/conversations/{cid}/messages", json={"content": "你好", "mode": "free"})
    assert r.status_code == 200
    msgs = v2_client.get(f"/api/conversations/{cid}/messages").json()
    assert len(msgs) == 2

    r = v2_client.post(f"/api/conversations/{cid}/stream", json={"content": "再聊", "mode": "free"})
    assert r.status_code == 200
    assert "data:" in r.text
    assert "[DONE]" in r.text


def test_voice_realtime_status_endpoint(client):
    res = client.get("/api/voice-realtime/status").json()
    assert res["available"] is False


def test_review_queue_lists_tech_notes(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "error", "severity": "high", "title": "x"}]},
        ensure_ascii=False,
    )
    queue = v2_client.get("/api/review/queue").json()
    assert any(item["note_id"] == note_id and item["reviewed"] is False for item in queue)

    v2_client.post(f"/api/notes/{note_id}/review")
    queue = v2_client.get("/api/review/queue").json()
    item = next(it for it in queue if it["note_id"] == note_id)
    assert item["reviewed"] is True
    assert item["open_findings"] == 1


def test_review_batch_endpoint(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "low", "title": "缺 X"}]},
        ensure_ascii=False,
    )
    r = v2_client.post("/api/review/batch", json={"note_ids": [note_id]})
    assert r.status_code == 200
    results = r.json()["results"]
    assert results[0]["ok"] is True
    assert results[0]["findings"] == 1


def test_update_transcript_endpoint(v2_client):
    import io

    r = v2_client.post(
        "/api/voice/upload",
        files={"file": ("q.wav", b"raw-audio", "audio/wav")},
    )
    # 没配置 asr_fn 时上传会 503，这里直接用 db 准备一条语音笔记
    from app import db, voice_notes
    from app.capabilities import ASRResult, ASRSegment

    conn = db.connect(v2_client.app.state.settings.db_path)
    note = voice_notes.create_voice_note(
        conn,
        v2_client.app.state.settings.data_dir,
        audio_bytes=b"raw",
        filename="v.wav",
        result=ASRResult(segments=[ASRSegment(0, 2, "原文本一"), ASRSegment(2, 4, "原文本二")], text="原文本一 原文本二"),
    )
    conn.close()

    resp = v2_client.put(f"/api/notes/{note.note_id}/transcript", json={"texts": ["改一", "改二"]})
    assert resp.status_code == 200
    assert [s["text"] for s in resp.json()["segments"]] == ["改一", "改二"]

    t = v2_client.get(f"/api/notes/{note.note_id}/transcript").json()
    assert t["segments"][1]["text"] == "改二"

    bad = v2_client.put(f"/api/notes/{note.note_id}/transcript", json={"texts": ["x"]})
    assert bad.status_code == 400

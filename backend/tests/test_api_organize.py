def _seed(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    (vault / "b.md").write_text("# 发布复盘\n\n见 [[上线计划]]。", encoding="utf-8")
    return client.post("/api/sources", json={"path": str(vault)}).json()


def test_fast_organize_endpoint(client, tmp_path):
    _seed(client, tmp_path)

    r = client.post("/api/organize/fast", json={})

    assert r.status_code == 200
    body = r.json()
    assert body["notes_indexed"] == 2
    assert body["links_resolved"] == 1


def test_search_endpoint_finds_note(client, tmp_path):
    _seed(client, tmp_path)
    client.post("/api/organize/fast", json={})

    r = client.post("/api/search", json={"query": "支付回调"})

    assert r.status_code == 200
    hits = r.json()
    assert len(hits) == 1
    assert "支付回调" in hits[0]["snippet"]


def test_deep_organize_enqueues_job(client, tmp_path):
    _seed(client, tmp_path)

    r = client.post("/api/organize/deep", json={})

    assert r.status_code == 200
    assert r.json()["note_count"] == 2
    jobs = client.get("/api/jobs").json()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "pending"
    assert client.get(f"/api/jobs/{r.json()['job_id']}").json()["kind"] == "deep_organize"


def test_get_missing_job_404(client):
    assert client.get("/api/jobs/9999").status_code == 404


def test_todos_endpoint_empty_initially(client, tmp_path):
    _seed(client, tmp_path)
    assert client.get("/api/todos").json() == []

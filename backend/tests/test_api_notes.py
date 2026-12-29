def test_add_source_and_sync(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# A\n\n见 [[B]]", encoding="utf-8")

    r = client.post("/api/sources", json={"path": str(vault)})
    assert r.status_code == 200
    body = r.json()
    assert body["sync"]["added"] == 1

    sources = client.get("/api/sources").json()
    assert len(sources) == 1
    assert sources[0]["path"] == str(vault)

    notes = client.get("/api/notes").json()
    assert len(notes) == 1
    detail = client.get(f"/api/notes/{notes[0]['id']}").json()
    assert detail["title"] == "A"
    assert detail["links"] == ["B"]


def test_add_source_invalid_path(client, tmp_path):
    r = client.post("/api/sources", json={"path": str(tmp_path / "missing")})
    assert r.status_code == 400


def test_sync_endpoint_reports_changes(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# A", encoding="utf-8")
    source_id = client.post("/api/sources", json={"path": str(vault)}).json()["id"]

    (vault / "b.md").write_text("# B", encoding="utf-8")
    r = client.post(f"/api/sources/{source_id}/sync")
    assert r.status_code == 200
    assert r.json()["added"] == 1
    assert len(client.get("/api/notes").json()) == 2


def test_get_missing_note_returns_404(client):
    assert client.get("/api/notes/9999").status_code == 404

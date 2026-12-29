import pytest


@pytest.fixture
def ocr_client(client):
    client.app.state.ocr_fn = lambda data, mime: "白板流程：提测 → 灰度 → 全量 → 复盘"
    return client


def test_upload_image_creates_note(ocr_client, tmp_path):
    r = ocr_client.post(
        "/api/images/upload",
        files={"file": ("白板.png", b"fake-png-bytes", "image/png")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["text_length"] > 0

    note = ocr_client.get(f"/api/notes/{body['note_id']}").json()
    assert note["note_type"] == "image"
    assert note["title"] == "白板"
    assert "提测" in note["body"]
    assert (tmp_path / "data" / "images").is_dir()


def test_upload_image_requires_ocr(client):
    r = client.post("/api/images/upload", files={"file": ("a.png", b"x", "image/png")})
    assert r.status_code == 503


def test_upload_image_rejects_empty(ocr_client):
    r = ocr_client.post("/api/images/upload", files={"file": ("a.png", b"", "image/png")})
    assert r.status_code == 400

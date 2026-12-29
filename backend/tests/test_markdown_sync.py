from app import db, repo
from app.markdown.sync import sync_source


def _setup(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    source_id = repo.upsert_source(conn, str(vault))
    return conn, vault, source_id


def test_sync_adds_notes_links_chunks(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    (vault / "plan.md").write_text(
        "---\ntags: [上线]\n---\n# 上线计划\n\n见 [[发布复盘]]。\n\n## 风险\n支付回调重试。\n",
        encoding="utf-8",
    )

    result = sync_source(conn, source_id, vault)

    assert (result.added, result.updated, result.removed, result.unchanged) == (1, 0, 0, 0)
    notes = repo.list_notes(conn)
    assert len(notes) == 1
    detail = repo.get_note_detail(conn, notes[0]["id"])
    assert detail["title"] == "上线计划"
    assert detail["tags"] == ["上线"]
    assert detail["links"] == ["发布复盘"]
    assert [c["heading"] for c in detail["chunks"]] == [None, "风险"]


def test_sync_unchanged_and_readonly(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# A\n\n内容", encoding="utf-8")
    before = (note_path.read_bytes(), note_path.stat().st_mtime_ns)

    sync_source(conn, source_id, vault)
    result = sync_source(conn, source_id, vault)

    assert result.unchanged == 1
    assert result.added == result.updated == 0
    after = (note_path.read_bytes(), note_path.stat().st_mtime_ns)
    assert before == after


def test_sync_updates_when_content_changes(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# 旧标题\n\n旧内容", encoding="utf-8")
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]

    note_path.write_text("# 新标题\n\n新内容 [[关联]]", encoding="utf-8")
    result = sync_source(conn, source_id, vault)

    assert result.updated == 1
    detail = repo.get_note_detail(conn, note_id)
    assert detail["title"] == "新标题"
    assert detail["links"] == ["关联"]
    assert detail["deep_status"] == "pending"


def test_sync_soft_deletes_and_revives(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# A", encoding="utf-8")
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]

    note_path.unlink()
    result = sync_source(conn, source_id, vault)

    assert result.removed == 1
    assert repo.list_notes(conn) == []
    assert repo.list_notes(conn, include_deleted=True)[0]["deleted_at"] is not None

    note_path.write_text("# A 回来了", encoding="utf-8")
    result = sync_source(conn, source_id, vault)

    assert result.added == 1
    detail = repo.get_note_detail(conn, note_id)
    assert detail["deleted_at"] is None
    assert detail["title"] == "A 回来了"

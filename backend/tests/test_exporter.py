from app import db, exporter, repo
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "ex.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试。", encoding="utf-8")
    (vault / "b.md").write_text("# 发布复盘\n\n文案排期。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    return conn


def test_export_markdown_writes_files(tmp_path):
    conn = _conn(tmp_path)
    out = tmp_path / "export"

    count = exporter.export_markdown(conn, out)

    assert count == 2
    files = sorted(p.name for p in out.iterdir())
    assert any("上线计划" in f for f in files)
    content = (out / files[0]).read_text(encoding="utf-8")
    assert "title:" in content


def test_backup_copies_db_and_exports(tmp_path):
    conn = _conn(tmp_path)
    db_path = tmp_path / "ex.db"
    target = tmp_path / "backups"

    result = exporter.backup(conn, db_path, target)

    assert result["notes_exported"] == 2
    backup_dir = Path(result["path"])
    assert (backup_dir / "shiyu.db").exists()
    assert (backup_dir / "notes").is_dir()
    assert len(list((backup_dir / "notes").iterdir())) == 2


from pathlib import Path  # noqa: E402

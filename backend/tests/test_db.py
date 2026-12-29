from app import db


def test_run_migrations_applies_init(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    applied = db.run_migrations(conn)

    assert applied[0] == "001_init.sql"
    assert "001_init.sql" in db.applied_migrations(conn)

    conn.execute("INSERT INTO app_state (key, value) VALUES ('k', 'v')")
    row = conn.execute("SELECT value FROM app_state WHERE key = 'k'").fetchone()
    assert row["value"] == "v"


def test_run_migrations_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    again = db.run_migrations(conn)

    assert again == []


def test_connect_enables_foreign_keys(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

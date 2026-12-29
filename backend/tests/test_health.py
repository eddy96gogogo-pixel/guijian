def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}


def test_status_initializes_data_dir_and_db(client, tmp_path):
    r = client.get("/api/status")
    assert r.status_code == 200
    body = r.json()
    assert body["db_ready"] is True
    assert body["port"] == 8787
    assert (tmp_path / "data" / "shiyu.db").exists()
    assert (tmp_path / "data" / "audio").is_dir()


def test_migrations_applied_on_startup(client, tmp_path):
    import sqlite3

    conn = sqlite3.connect(tmp_path / "data" / "shiyu.db")
    rows = conn.execute("SELECT name FROM schema_migrations").fetchall()
    assert ("001_init.sql",) in rows

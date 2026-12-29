from app import db
from app.agents import store


def _conn(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', 'A', 0, 0, 'now'), (2, 1, 'b.md', 'h2', 'B', 0, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_run_lifecycle(tmp_path):
    conn = _conn(tmp_path)
    run_id = store.start_run(conn, "capture", {"text": "hello"})
    store.finish_run(conn, run_id, status="done", output={"ok": True})

    runs = store.list_runs(conn)
    assert runs[0]["agent"] == "capture"
    assert runs[0]["status"] == "done"


def test_topic_save_and_list_with_notes(tmp_path):
    conn = _conn(tmp_path)
    topic_id = store.save_topic(conn, "上线", "上线前准备", [1, 2])

    topics = store.list_topics(conn)
    assert topics[0]["id"] == topic_id
    assert topics[0]["name"] == "上线"
    assert topics[0]["note_ids"] == [1, 2]


def test_topic_upsert_replaces_notes(tmp_path):
    conn = _conn(tmp_path)
    store.save_topic(conn, "上线", "旧", [1, 2])
    store.save_topic(conn, "上线", "新", [1])
    topic = store.list_topics(conn)[0]
    assert topic["summary"] == "新"
    assert topic["note_ids"] == [1]


def test_brief_latest(tmp_path):
    conn = _conn(tmp_path)
    store.save_brief(conn, "daily", "第一版")
    store.save_brief(conn, "daily", "第二版")
    assert store.latest_brief(conn, "daily")["content"] == "第二版"
    assert store.latest_brief(conn, "weekly") is None

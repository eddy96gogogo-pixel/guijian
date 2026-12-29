import json

from app import db
from app.agents import store
from app.agents.librarian import rebuild_topics


def _conn(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    for i in (1, 2, 3):
        conn.execute(
            """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
                   file_mtime, updated_at)
               VALUES (?, 1, ?, ?, ?, ?, 10, 0, 'now')""",
            (i, f"{i}.md", f"h{i}", f"笔记{i}", "支付回调重试还没验证" if i < 3 else "天气不错"),
        )
    conn.commit()
    return conn


def test_librarian_persists_topics(tmp_path):
    conn = _conn(tmp_path)

    def chat(msgs):
        return json.dumps(
            {"topics": [{"name": "上线", "summary": "上线准备", "note_ids": [1, 2, 99]}]},
            ensure_ascii=False,
        )

    state = rebuild_topics(conn, chat)

    assert state["topics"][0]["note_ids"] == [1, 2]
    topics = store.list_topics(conn)
    assert topics[0]["name"] == "上线"
    assert topics[0]["note_ids"] == [1, 2]


def test_librarian_handles_empty_library(tmp_path):
    conn = db.connect(tmp_path / "e.db")
    db.run_migrations(conn)
    state = rebuild_topics(conn, lambda msgs: "{}")
    assert state["topics"] == []


def test_librarian_records_error_on_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = rebuild_topics(conn, lambda msgs: "oops")
    assert state.get("error")

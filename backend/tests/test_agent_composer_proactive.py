from app import db
from app.agents import store
from app.agents.composer import compose_weekly
from app.agents.proactive import generate_daily_brief


def _conn(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, created_at, updated_at)
           VALUES (1, 1, 'a.md', 'h', '上线计划', '支付回调重试还没验证', 10, 0,
               datetime('now'), 'now')"""
    )
    conn.execute("INSERT INTO todos (note_id, text, due) VALUES (1, '验证支付回调', '明天')")
    conn.commit()
    return conn


def test_composer_saves_weekly_draft(tmp_path):
    conn = _conn(tmp_path)
    state = compose_weekly(conn, lambda msgs: "# 本周复盘\n已完成……")
    assert "本周复盘" in state["draft"]
    assert store.latest_brief(conn, "weekly")["content"].startswith("# 本周复盘")


def test_proactive_generates_daily_brief_from_facts(tmp_path):
    conn = _conn(tmp_path)
    captured = {}

    def chat(msgs):
        captured["user"] = msgs[1]["content"]
        return "今日简报：1 条待办"

    state = generate_daily_brief(conn, chat)

    assert state["brief"] == "今日简报：1 条待办"
    assert "验证支付回调" in captured["user"]
    assert store.latest_brief(conn, "daily")["content"] == "今日简报：1 条待办"

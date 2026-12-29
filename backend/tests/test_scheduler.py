from datetime import datetime

from app import db, scheduler
from app.capabilities import Capability, ModelConfig, ProviderKind
from app import model_store


def _conn(tmp_path):
    conn = db.connect(tmp_path / "sc.db")
    db.run_migrations(conn)
    return conn


def test_default_schedule_is_enabled():
    conn = _conn(__import__("pathlib").Path("/tmp"))
    sched = scheduler.get_schedule(conn)
    assert sched["daily_enabled"] is True
    assert sched["daily_time"] == "08:00"
    assert sched["weekly_enabled"] is True


def test_due_daily_respects_time_and_last_date():
    now = datetime(2026, 12, 29, 8, 30)
    assert scheduler.due_daily(now, "", "08:00") is True
    assert scheduler.due_daily(now, "2026-12-29", "08:00") is False
    assert scheduler.due_daily(datetime(2026, 12, 29, 7, 0), "", "08:00") is False


def test_due_weekly_only_on_sunday():
    sunday = datetime(2026, 1, 4, 20, 30)   # 2026-01-04 is Sunday
    monday = datetime(2026, 1, 5, 20, 30)
    assert scheduler.due_weekly(sunday, "", "20:00") is True
    assert scheduler.due_weekly(sunday, "2026-01-04", "20:00") is False
    assert scheduler.due_weekly(monday, "", "20:00") is False


class _State:
    def __init__(self, chat_fn):
        self.chat_fn = chat_fn


def test_run_due_generates_daily_brief(tmp_path):
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, created_at, updated_at)
           VALUES (1, 1, 'a.md', 'h', '上线计划', '内容', 2, 0, datetime('now'), 'now')"""
    )
    conn.commit()

    ran = scheduler.run_due(
        conn, _State(lambda msgs: "今日简报"), now=datetime(2026, 12, 29, 8, 30)
    )

    assert "daily" in ran
    row = conn.execute("SELECT content FROM briefs WHERE kind='daily' ORDER BY id DESC").fetchone()
    assert row["content"] == "今日简报"
    assert scheduler.get_schedule(conn)["last_daily"] == "2026-12-29"


def test_run_due_no_chat_fn_returns_empty(tmp_path):
    conn = _conn(tmp_path)
    assert scheduler.run_due(conn, _State(None), now=datetime(2026, 12, 29, 9, 0)) == []


def test_set_schedule_updates(tmp_path):
    conn = _conn(tmp_path)
    sched = scheduler.set_schedule(conn, daily_enabled=False, daily_time="09:30")
    assert sched["daily_enabled"] is False
    assert sched["daily_time"] == "09:30"

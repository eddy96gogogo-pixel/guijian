import pytest

from app import db
from app.agents import approvals


def _conn(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    db.run_migrations(conn)
    return conn


def test_propose_and_list_pending(tmp_path):
    conn = _conn(tmp_path)
    approval_id = approvals.propose(conn, "merge_notes", {"note_ids": [1, 2]})
    rows = approvals.list_approvals(conn, status="pending")
    assert rows[0]["id"] == approval_id
    assert rows[0]["payload"] == {"note_ids": [1, 2]}
    with pytest.raises(ValueError):
        approvals.propose(conn, "delete_everything", {})


def test_decide_runs_executor_only_when_approved(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def executor(conn, action, payload):
        calls.append((action, payload))

    a1 = approvals.propose(conn, "create_topic", {"name": "上线", "note_ids": [1]})
    a2 = approvals.propose(conn, "rewrite_note", {"note_id": 1})

    result = approvals.decide(conn, a1, True, executor)
    assert result["status"] == "approved"
    assert calls == [("create_topic", {"name": "上线", "note_ids": [1]})]

    result = approvals.decide(conn, a2, False, executor)
    assert result["status"] == "rejected"
    assert len(calls) == 1

    with pytest.raises(ValueError):
        approvals.decide(conn, a1, True, executor)

from app import db, jobs


def _conn(tmp_path):
    conn = db.connect(tmp_path / "j.db")
    db.run_migrations(conn)
    return conn


def test_enqueue_and_get_job(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "fast_organize", {"source_id": 1})

    job = jobs.get_job(conn, job_id)

    assert job is not None
    assert job.kind == "fast_organize"
    assert job.status == "pending"
    assert job.payload == {"source_id": 1}


def test_run_pending_executes_handler_and_updates_progress(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "demo", {"n": 2})

    def handler(conn, payload, job):
        for i in range(payload["n"]):
            jobs.update_progress(conn, job.id, i + 1, payload["n"])

    processed = jobs.run_pending(conn, {"demo": handler})

    assert processed == 1
    job = jobs.get_job(conn, job_id)
    assert job.status == "done"
    assert (job.progress, job.total) == (2, 2)


def test_run_pending_marks_failed_on_error(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "bad", {})

    def handler(conn, payload, job):
        raise RuntimeError("boom")

    jobs.run_pending(conn, {"bad": handler})

    job = jobs.get_job(conn, job_id)
    assert job.status == "failed"
    assert "boom" in job.error


def test_run_pending_handles_unknown_kind(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "mystery", {})

    jobs.run_pending(conn, {})

    assert jobs.get_job(conn, job_id).status == "failed"


def test_run_pending_respects_limit_and_fifo(tmp_path):
    conn = _conn(tmp_path)
    first = jobs.enqueue(conn, "demo", {})
    second = jobs.enqueue(conn, "demo", {})
    seen = []

    def handler(conn, payload, job):
        seen.append(job.id)

    processed = jobs.run_pending(conn, {"demo": handler}, limit=1)

    assert processed == 1
    assert seen == [first]
    assert jobs.get_job(conn, first).status == "done"
    assert jobs.get_job(conn, second).status == "pending"

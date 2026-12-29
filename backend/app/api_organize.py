from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db, jobs, model_store, organize, search
from .capabilities import Capability

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class FastOrganizeRequest(BaseModel):
    source_id: int | None = None
    note_ids: list[int] | None = None
    force: bool = False


class DeepOrganizeRequest(BaseModel):
    note_ids: list[int] | None = None


class SearchRequest(BaseModel):
    query: str
    limit: int = 10


@router.post("/organize/fast")
def organize_fast(request: Request, body: FastOrganizeRequest):
    conn = _conn(request)
    try:
        note_ids = body.note_ids
        if body.source_id is not None:
            rows = conn.execute(
                "SELECT id FROM notes WHERE source_id = ? AND deleted_at IS NULL",
                (body.source_id,),
            ).fetchall()
            note_ids = [int(r["id"]) for r in rows]
        embed_fn = getattr(request.app.state, "embed_fn", None)
        emb_cfg = model_store.get_model_config(conn, Capability.EMBEDDING)
        embedding_model = (emb_cfg.model if emb_cfg and emb_cfg.model else "bge-small-zh")
        result = organize.fast_organize(
            conn, note_ids=note_ids, embed_fn=embed_fn, embedding_model=embedding_model,
            force=body.force,
        )
        return {
            "notes_indexed": result.notes_indexed,
            "chunks_indexed": result.chunks_indexed,
            "chunks_embedded": result.chunks_embedded,
            "links_resolved": result.links_resolved,
            "embedding_enabled": embed_fn is not None,
        }
    finally:
        conn.close()


@router.post("/organize/deep")
def organize_deep(request: Request, body: DeepOrganizeRequest):
    conn = _conn(request)
    try:
        if body.note_ids is None:
            rows = conn.execute(
                "SELECT id FROM notes WHERE deleted_at IS NULL AND deep_status = 'pending' ORDER BY id"
            ).fetchall()
            note_ids = [int(r["id"]) for r in rows]
        else:
            note_ids = list(body.note_ids)
        job_id = jobs.enqueue(conn, "deep_organize", {"note_ids": note_ids})
        return {"job_id": job_id, "note_count": len(note_ids)}
    finally:
        conn.close()


@router.get("/jobs")
def list_jobs(request: Request, limit: int = 20):
    conn = _conn(request)
    try:
        return [
            {
                "id": j.id,
                "kind": j.kind,
                "status": j.status,
                "progress": j.progress,
                "total": j.total,
                "error": j.error,
            }
            for j in jobs.list_jobs(conn, limit=limit)
        ]
    finally:
        conn.close()


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: int):
    conn = _conn(request)
    try:
        job = jobs.get_job(conn, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="not found")
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "progress": job.progress,
            "total": job.total,
            "error": job.error,
        }
    finally:
        conn.close()


@router.post("/search")
def search_notes(request: Request, body: SearchRequest):
    conn = _conn(request)
    try:
        embed_fn = getattr(request.app.state, "embed_fn", None)
        if embed_fn is not None:
            hits = search.hybrid_search(conn, body.query, embed_fn, limit=body.limit)
        else:
            hits = search.keyword_search(conn, body.query, limit=body.limit)
        return [
            {
                "note_id": h.note_id,
                "chunk_id": h.chunk_id,
                "score": h.score,
                "snippet": h.snippet,
                "heading": h.heading,
            }
            for h in hits
        ]
    finally:
        conn.close()


@router.get("/todos")
def list_todos(request: Request):
    conn = _conn(request)
    try:
        rows = conn.execute(
            """SELECT t.id, t.note_id, t.text, t.due, t.done, n.title AS note_title
               FROM todos t JOIN notes n ON n.id = t.note_id
               WHERE n.deleted_at IS NULL
               ORDER BY t.done, t.id"""
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db, repo
from .markdown.sync import sync_source

router = APIRouter(prefix="/api")


def _conn(request: Request):
    cfg = request.app.state.settings
    return db.connect(cfg.db_path)


class AddSourceRequest(BaseModel):
    path: str


@router.get("/sources")
def list_sources(request: Request):
    conn = _conn(request)
    try:
        return repo.list_sources(conn)
    finally:
        conn.close()


@router.post("/sources")
def add_source(request: Request, body: AddSourceRequest):
    path = Path(body.path).expanduser().resolve()
    if not path.is_dir():
        raise HTTPException(status_code=400, detail="path must be an existing directory")
    conn = _conn(request)
    try:
        source_id = repo.upsert_source(conn, str(path))
        result = sync_source(conn, source_id, path)
        return {
            "id": source_id,
            "path": str(path),
            "sync": {
                "added": result.added,
                "updated": result.updated,
                "removed": result.removed,
                "unchanged": result.unchanged,
            },
        }
    finally:
        conn.close()


@router.post("/sources/{source_id}/sync")
def sync(request: Request, source_id: int):
    conn = _conn(request)
    try:
        row = conn.execute("SELECT path FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="not found")
        path = Path(row["path"])
        if not path.is_dir():
            raise HTTPException(status_code=400, detail="source directory not found")
        result = sync_source(conn, source_id, path)
        return {
            "added": result.added,
            "updated": result.updated,
            "removed": result.removed,
            "unchanged": result.unchanged,
        }
    finally:
        conn.close()


@router.get("/notes")
def list_notes(request: Request, include_deleted: bool = False):
    conn = _conn(request)
    try:
        return repo.list_notes(conn, include_deleted=include_deleted)
    finally:
        conn.close()


@router.get("/notes/{note_id}")
def get_note(request: Request, note_id: int):
    conn = _conn(request)
    try:
        detail = repo.get_note_detail(conn, note_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="not found")
        return detail
    finally:
        conn.close()

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db, exporter

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class ExportRequest(BaseModel):
    path: str


@router.post("/export")
def export_notes(request: Request, body: ExportRequest):
    target = Path(body.path).expanduser()
    if not target.is_absolute():
        raise HTTPException(status_code=400, detail="path must be absolute")
    conn = _conn(request)
    try:
        count = exporter.export_markdown(conn, target)
        return {"path": str(target), "exported": count}
    finally:
        conn.close()


@router.post("/backup")
def backup_now(request: Request, body: ExportRequest):
    target = Path(body.path).expanduser()
    if not target.is_absolute():
        raise HTTPException(status_code=400, detail="path must be absolute")
    cfg = request.app.state.settings
    conn = _conn(request)
    try:
        result = exporter.backup(conn, cfg.db_path, target)
        return result
    finally:
        conn.close()

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from . import db, repo

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


@router.post("/images/upload")
async def upload_image(request: Request, file: UploadFile = File(...)):
    """图片上传 → OCR 抽取文字 → 生成一篇 note_type='image' 的笔记。"""
    ocr_fn = getattr(request.app.state, "ocr_fn", None)
    if ocr_fn is None:
        raise HTTPException(status_code=503, detail="ocr not configured")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty image")
    mime = file.content_type or "image/png"
    filename = file.filename or "image.png"
    try:
        text = ocr_fn(data, mime)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"ocr failed: {exc}") from exc

    cfg = request.app.state.settings
    images_dir = cfg.data_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()[:32]
    suffix = Path(filename).suffix or ".png"
    image_path = images_dir / f"{digest}{suffix}"
    image_path.write_bytes(data)

    conn = _conn(request)
    try:
        source_id = repo.upsert_source(conn, "images", "image")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        title = Path(filename).stem.strip() or "图片笔记"
        cur = conn.execute(
            """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
                   word_count, file_mtime, created_at, updated_at, deep_status)
               VALUES (?, ?, ?, ?, 'image', ?, ?, ?, ?, ?, 'done')""",
            (
                source_id,
                f"images/{image_path.name}",
                digest,
                title,
                text.strip(),
                len(text.strip()),
                image_path.stat().st_mtime,
                now,
                now,
            ),
        )
        note_id = int(cur.lastrowid)
        conn.commit()
        return {"note_id": note_id, "title": title, "text_length": len(text.strip()), "image": str(image_path)}
    finally:
        conn.close()

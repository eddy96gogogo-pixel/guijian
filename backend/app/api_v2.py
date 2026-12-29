from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import db, voice_notes
from .agents import chat as chat_agent
from .agents import drafts as draft_store
from .agents import reviewer
from .agents import voice_realtime
from .agents.runtime import ChatFn

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


def _chat_fn(request: Request) -> ChatFn:
    fn = getattr(request.app.state, "chat_fn", None)
    if fn is None:
        raise HTTPException(status_code=503, detail="chat model not configured")
    return fn


class StatusUpdate(BaseModel):
    status: str


class DraftRequest(BaseModel):
    requirements: str = ""


class DraftUpdate(BaseModel):
    title: str | None = None
    body: str | None = None


class ConversationCreate(BaseModel):
    title: str = "新对话"


class MessageRequest(BaseModel):
    content: str
    mode: str = "notes"


class TechMark(BaseModel):
    is_tech: bool = True


class ReviewBatchRequest(BaseModel):
    note_ids: list[int]


DRAFT_PROMPT = (
    "你是技术笔记写作助手。请根据给定的缺失知识点与要求，写一篇中文知识点笔记草稿。"
    "只返回 JSON：{\"title\": \"标题\", \"body\": \"Markdown 正文\", \"tags\": [\"标签\"]}。"
)


def _generate_draft(conn, finding, requirements: str, chat_fn: ChatFn) -> int:
    payload = (
        f"缺失知识点：{finding['title']}\n说明：{finding['detail']}\n建议：{finding['suggestion']}\n"
        f"用户要求：{requirements or '无'}"
    )
    messages = [
        {"role": "system", "content": DRAFT_PROMPT},
        {"role": "user", "content": payload},
    ]
    raw = chat_fn(messages)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"title": finding["title"], "body": raw, "tags": []}
    return draft_store.create_draft(
        conn,
        title=str(data.get("title") or finding["title"]),
        body=str(data.get("body") or raw),
        tags=list(data.get("tags") or []),
        source_finding_id=int(finding["id"]),
        source_note_id=int(finding["note_id"]),
    )


@router.post("/notes/{note_id}/review")
def review_note(request: Request, note_id: int):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = reviewer.review_note(conn, note_id, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        rows = conn.execute(
            "SELECT id, kind, severity, title, detail, suggestion, evidence_json, needs_review, status "
            "FROM review_findings WHERE note_id = ? AND status = 'open' ORDER BY id",
            (note_id,),
        ).fetchall()
        return {
            "findings": [
                {**dict(r), "evidence": json.loads(r["evidence_json"] or "[]")} for r in rows
            ],
            "related": state.get("related", []),
        }
    finally:
        conn.close()


@router.get("/notes/{note_id}/findings")
def list_findings(request: Request, note_id: int):
    conn = _conn(request)
    try:
        rows = conn.execute(
            "SELECT id, kind, severity, title, detail, suggestion, evidence_json, needs_review, status "
            "FROM review_findings WHERE note_id = ? ORDER BY id",
            (note_id,),
        ).fetchall()
        return [
            {**dict(r), "evidence": json.loads(r["evidence_json"] or "[]")} for r in rows
        ]
    finally:
        conn.close()


@router.patch("/findings/{finding_id}")
def update_finding(request: Request, finding_id: int, body: StatusUpdate):
    if body.status not in {"open", "ignored", "fixed", "drafted"}:
        raise HTTPException(status_code=400, detail="invalid status")
    conn = _conn(request)
    try:
        cur = conn.execute(
            "UPDATE review_findings SET status = ? WHERE id = ?", (body.status, finding_id)
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="not found")
        return {"id": finding_id, "status": body.status}
    finally:
        conn.close()


@router.post("/findings/{finding_id}/draft")
def draft_from_finding(request: Request, finding_id: int, body: DraftRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        row = conn.execute("SELECT * FROM review_findings WHERE id = ?", (finding_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="not found")
        draft_id = _generate_draft(conn, dict(row), body.requirements, chat_fn)
        return {"draft_id": draft_id}
    finally:
        conn.close()


@router.get("/drafts")
def list_drafts(request: Request, status: str | None = "draft"):
    conn = _conn(request)
    try:
        return draft_store.list_drafts(conn, status=status)
    finally:
        conn.close()


@router.patch("/drafts/{draft_id}")
def update_draft(request: Request, draft_id: int, body: DraftUpdate):
    conn = _conn(request)
    try:
        try:
            draft_store.update_draft(conn, draft_id, title=body.title, body=body.body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return draft_store.get_draft(conn, draft_id)
    finally:
        conn.close()


@router.post("/drafts/{draft_id}/accept")
def accept_draft(request: Request, draft_id: int):
    conn = _conn(request)
    try:
        try:
            note_id = draft_store.accept_draft(conn, draft_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"draft_id": draft_id, "note_id": note_id}
    finally:
        conn.close()


@router.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    conn = _conn(request)
    try:
        try:
            draft_store.reject_draft(conn, draft_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"draft_id": draft_id, "status": "rejected"}
    finally:
        conn.close()


@router.post("/notes/{note_id}/tech-mark")
def tech_mark(request: Request, note_id: int, body: TechMark):
    conn = _conn(request)
    try:
        reviewer.mark_tech_note(conn, note_id, body.is_tech)
        return {"note_id": note_id, "is_tech": body.is_tech}
    finally:
        conn.close()


@router.get("/conversations")
def list_conversations(request: Request):
    conn = _conn(request)
    try:
        return chat_agent.list_conversations(conn)
    finally:
        conn.close()


@router.post("/conversations")
def create_conversation(request: Request, body: ConversationCreate):
    conn = _conn(request)
    try:
        cid = chat_agent.create_conversation(conn, body.title)
        return {"id": cid, "title": body.title}
    finally:
        conn.close()


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(request: Request, conversation_id: int):
    conn = _conn(request)
    try:
        return chat_agent.list_messages(conn, conversation_id)
    finally:
        conn.close()


@router.post("/conversations/{conversation_id}/messages")
def send_message(request: Request, conversation_id: int, body: MessageRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        return chat_agent.answer_in_conversation(
            conn, conversation_id, body.content, chat_fn, mode=body.mode
        )
    finally:
        conn.close()


@router.post("/conversations/{conversation_id}/stream")
def stream_message(request: Request, conversation_id: int, body: MessageRequest):
    chat_fn = _chat_fn(request)
    db_path = request.app.state.settings.db_path

    def event_stream():
        # SSE 生成器会被 Starlette 在线程池里逐次迭代，连接必须在这里创建并允许跨线程
        conn = db.connect(db_path, check_same_thread=False)
        try:
            for piece in chat_agent.stream_answer(
                conn, conversation_id, body.content, chat_fn, mode=body.mode
            ):
                yield f"data: {json.dumps({'delta': piece}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            conn.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/voice-realtime/status")
def voice_realtime_status(request: Request):
    conn = _conn(request)
    try:
        return voice_realtime.realtime_available(conn)
    finally:
        conn.close()


@router.get("/review/queue")
def review_queue(request: Request):
    """待审查队列：技术笔记列表 + 是否已审查 + 未处理问题数。"""
    conn = _conn(request)
    try:
        rows = conn.execute(
            "SELECT id, title, note_type, updated_at FROM notes WHERE deleted_at IS NULL ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        items = []
        for r in rows:
            nid = int(r["id"])
            if not reviewer.is_tech_note(conn, nid):
                continue
            agg = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_count "
                "FROM review_findings WHERE note_id = ?",
                (nid,),
            ).fetchone()
            total = int(agg["total"] or 0)
            items.append(
                {
                    "note_id": nid,
                    "title": r["title"],
                    "note_type": r["note_type"],
                    "reviewed": total > 0,
                    "open_findings": int(agg["open_count"] or 0),
                }
            )
        items.sort(key=lambda it: (it["reviewed"], it["note_id"]))
        return items
    finally:
        conn.close()


@router.post("/review/batch")
def review_batch(request: Request, body: ReviewBatchRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        results = []
        for nid in body.note_ids:
            try:
                state = reviewer.review_note(conn, nid, chat_fn)
            except Exception as exc:  # noqa: BLE001
                results.append({"note_id": nid, "ok": False, "error": str(exc)})
                continue
            if state.get("error"):
                results.append({"note_id": nid, "ok": False, "error": state["error"]})
            else:
                results.append(
                    {"note_id": nid, "ok": True, "findings": len(state.get("findings") or [])}
                )
        return {"results": results}
    finally:
        conn.close()


class TranscriptUpdate(BaseModel):
    texts: list[str]


@router.put("/notes/{note_id}/transcript")
def update_transcript_endpoint(request: Request, note_id: int, body: TranscriptUpdate):
    """人工编辑转写文本（ASR 不准确时纠正），同步更新笔记正文。"""
    conn = _conn(request)
    try:
        try:
            segments = voice_notes.update_transcript(conn, note_id, body.texts)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"note_id": note_id, "segments": segments}
    finally:
        conn.close()

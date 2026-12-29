from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db
from .agents import store as agent_store
from .agents.approvals import decide, default_executor, list_approvals, propose
from .agents.capture import run_capture
from .agents.composer import compose_weekly
from .agents.librarian import rebuild_topics
from .agents.proactive import generate_daily_brief
from .agents.query import answer_question

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


def _chat_fn(request: Request):
    fn = getattr(request.app.state, "chat_fn", None)
    if fn is None:
        raise HTTPException(status_code=503, detail="chat model not configured")
    return fn


class AskRequest(BaseModel):
    question: str
    limit: int = 10


class CaptureRequest(BaseModel):
    text: str


class ApprovalDecision(BaseModel):
    approve: bool


@router.post("/ask")
def ask(request: Request, body: AskRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = answer_question(conn, body.question, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {
            "answer": state.get("answer", ""),
            "citations": state.get("citations", []),
            "tool_trace": state.get("tool_trace", []),
        }
    finally:
        conn.close()


@router.post("/capture")
def capture(request: Request, body: CaptureRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = run_capture(conn, body.text, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {
            "note_id": state.get("saved_note_id"),
            "structured": state.get("structured", {}),
            "related": state.get("related", []),
        }
    finally:
        conn.close()


@router.post("/topics/rebuild")
def topics_rebuild(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = rebuild_topics(conn, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {"topics": state.get("topics", [])}
    finally:
        conn.close()


@router.get("/topics")
def list_topics(request: Request):
    conn = _conn(request)
    try:
        return agent_store.list_topics(conn)
    finally:
        conn.close()


@router.post("/briefs/daily")
def daily_brief(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = generate_daily_brief(conn, chat_fn)
        return {"brief": state.get("brief", "")}
    finally:
        conn.close()


@router.post("/briefs/weekly")
def weekly_brief(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = compose_weekly(conn, chat_fn)
        return {"draft": state.get("draft", "")}
    finally:
        conn.close()


@router.get("/briefs/{kind}")
def get_brief(request: Request, kind: str):
    conn = _conn(request)
    try:
        brief = agent_store.latest_brief(conn, kind)
        if brief is None:
            raise HTTPException(status_code=404, detail="not found")
        return brief
    finally:
        conn.close()


@router.get("/approvals")
def get_approvals(request: Request, status: str | None = None):
    conn = _conn(request)
    try:
        return list_approvals(conn, status=status)
    finally:
        conn.close()


@router.post("/approvals/{approval_id}/decide")
def decide_approval(request: Request, approval_id: int, body: ApprovalDecision):
    conn = _conn(request)
    try:
        try:
            return decide(conn, approval_id, body.approve, default_executor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        conn.close()

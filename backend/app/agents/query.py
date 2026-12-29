from __future__ import annotations

import json
import sqlite3
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import tools
from .runtime import ChatFn, parse_json_object

MAX_ITERATIONS = 4

PLANNER_PROMPT = (
    "你是一个个人知识库的问答助手。你可以调用下面的工具：\n"
    + tools.describe_tools()
    + "\n\n每一轮只返回一个 JSON 对象：\n"
    '- 需要查资料时：{"action": "tool", "tool": "工具名", "args": {...}}\n'
    '- 能回答时：{"action": "answer", "answer": "回答文本", "citations": [{"note_id": 1, "time": "0:07" 或 null}]}\n'
    "最多调用 4 轮工具；回答要基于工具返回的内容，不确定就说明不确定。"
)


class QueryState(TypedDict, total=False):
    question: str
    history: list[dict]
    iterations: int
    answer: str
    citations: list[dict]
    tool_trace: list[dict]
    error: str


def _format_history(state: QueryState) -> str:
    lines = []
    for step in state.get("tool_trace") or []:
        lines.append(f"调用 {step['tool']}({json.dumps(step['args'], ensure_ascii=False)}) → {step['result']}")
    return "\n".join(lines)


def _plan(state: QueryState, chat_fn: ChatFn) -> QueryState:
    history = _format_history(state)
    messages = [
        {"role": "system", "content": PLANNER_PROMPT},
        {
            "role": "user",
            "content": f"问题：{state['question']}\n\n已有工具结果：\n{history or '（无）'}",
        },
    ]
    try:
        decision = parse_json_object(chat_fn(messages))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

    action = decision.get("action")
    if action == "answer":
        return {
            "answer": str(decision.get("answer") or ""),
            "citations": list(decision.get("citations") or []),
        }
    if action == "tool":
        return {
            "tool_trace": [
                *(state.get("tool_trace") or []),
                {
                    "tool": decision.get("tool"),
                    "args": decision.get("args") or {},
                    "result": "__PENDING__",
                    "decision": decision,
                },
            ],
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    return {"error": f"unexpected action: {action}"}


def _execute_tools(state: QueryState, conn: sqlite3.Connection) -> QueryState:
    trace = list(state.get("tool_trace") or [])
    last = trace[-1]
    try:
        result = tools.execute(conn, last["tool"], last["args"])
    except Exception as exc:  # noqa: BLE001
        result = {"error": str(exc)}
    last["result"] = json.dumps(result, ensure_ascii=False, default=str)[:2000]
    last.pop("decision", None)
    return {"tool_trace": trace}


def _route(state: QueryState) -> str:
    if state.get("error"):
        return "end"
    if state.get("answer"):
        return "end"
    if state.get("iterations", 0) > MAX_ITERATIONS:
        return "end"
    return "tools"


def build_query_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(QueryState)
    builder.add_node("plan", lambda s: _plan(s, chat_fn))
    builder.add_node("tools", lambda s: _execute_tools(s, conn))
    builder.add_edge(START, "plan")
    builder.add_conditional_edges("plan", _route, {"tools": "tools", "end": "finish"})
    builder.add_edge("tools", "plan")
    builder.add_node("finish", lambda s: s)
    builder.add_edge("finish", END)
    return builder.compile()


def answer_question(
    conn: sqlite3.Connection, question: str, chat_fn: ChatFn
) -> QueryState:
    graph = build_query_graph(conn, chat_fn)
    state = graph.invoke({"question": question, "iterations": 0})
    if not state.get("answer") and not state.get("error"):
        state["answer"] = "（未能在限定步数内得出结论）"
    return state

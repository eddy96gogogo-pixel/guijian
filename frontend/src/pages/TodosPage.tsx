import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { fetchTodos } from "../api";

export default function TodosPage() {
  const todos = useQuery({ queryKey: ["todos"], queryFn: fetchTodos });
  const list = todos.data ?? [];
  const overdue = list.filter((t) => !t.done && t.due && t.due.includes("逾期"));
  const rest = list.filter((t) => !overdue.includes(t));

  return (
    <div className="page">
      <header className="topbar"><h1>待办</h1></header>
      <section className="content grid-2">
        <div className="panel">
          <div className="panel-head"><h2>待处理</h2></div>
          <ul className="list">
            {rest.map((t) => (
              <li key={t.id}>
                <div>{t.text}</div>
                <div className="row">
                  {t.due && <span className="pill warn">{t.due}</span>}
                  <Link className="tag" to={`/notes/${t.note_id}`}>来自笔记 #{t.note_id}</Link>
                </div>
              </li>
            ))}
            {rest.length === 0 && <li className="muted">暂无待办。</li>}
          </ul>
        </div>
        <div className="panel">
          <div className="panel-head"><h2>已逾期</h2></div>
          <ul className="list">
            {overdue.map((t) => (
              <li key={t.id}>{t.text} <span className="pill err">{t.due}</span></li>
            ))}
            {overdue.length === 0 && <li className="muted">没有逾期项。</li>}
          </ul>
        </div>
      </section>
    </div>
  );
}

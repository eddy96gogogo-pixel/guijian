import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fetchNotes, fetchReviewQueue, fetchTopics, reviewBatch } from "../api";
import NoteDetail from "../components/NoteDetail";

type Tab = "all" | "topics" | "pending" | "review";

export default function NotesPage() {
  const params = useParams();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>("all");
  const [keyword, setKeyword] = useState("");
  const qc = useQueryClient();
  const notes = useQuery({ queryKey: ["notes"], queryFn: fetchNotes });
  const topics = useQuery({ queryKey: ["topics"], queryFn: fetchTopics });
  const queue = useQuery({ queryKey: ["review-queue"], queryFn: fetchReviewQueue, enabled: tab === "review" });
  const batch = useMutation({
    mutationFn: (ids: number[]) => reviewBatch(ids),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["review-queue"] });
      qc.invalidateQueries({ queryKey: ["findings"] });
    },
  });

  const selectedId = params.noteId ? Number(params.noteId) : null;
  const filtered = useMemo(() => {
    const list = notes.data ?? [];
    if (tab === "pending") return list.filter((n) => n.deep_status === "pending");
    const kw = keyword.trim().toLowerCase();
    if (!kw) return list;
    return list.filter((n) => n.title.toLowerCase().includes(kw) || n.body.toLowerCase().includes(kw));
  }, [notes.data, tab, keyword]);

  return (
    <div className="page">
      <header className="topbar">
        <h1>笔记库</h1>
        <div className="topbar-right"><span className="mode-pill">只读接入 · 原文件不改</span></div>
      </header>
      <section className="content">
        <div className="notes-layout">
          <aside className="panel">
            <div className="tabs">
              {([
                ["all", "全部"],
                ["topics", "主题"],
                ["pending", "待整理"],
                ["review", "待审查"],
              ] as [Tab, string][]).map(([key, label]) => (
                <button key={key} className={"tab" + (tab === key ? " is-active" : "")} onClick={() => setTab(key)}>
                  {label}
                </button>
              ))}
            </div>
            {tab === "review" ? (
              <div>
                <div style={{ padding: 9 }} className="row">
                  <button
                    className="btn btn-primary"
                    disabled={batch.isPending || (queue.data ?? []).length === 0}
                    onClick={() => batch.mutate((queue.data ?? []).map((q) => q.note_id))}
                  >
                    {batch.isPending ? "批量审查中…" : "全部审查"}
                  </button>
                  <button
                    className="btn"
                    disabled={batch.isPending || (queue.data ?? []).filter((q) => !q.reviewed).length === 0}
                    onClick={() => batch.mutate((queue.data ?? []).filter((q) => !q.reviewed).map((q) => q.note_id))}
                  >
                    审查未审项
                  </button>
                </div>
                {batch.isSuccess && (
                  <p className="muted" style={{ padding: "0 12px", margin: 0 }}>
                    已处理 {batch.data.results.filter((r) => r.ok).length} / {batch.data.results.length} 篇
                  </p>
                )}
                <ul className="list">
                  {(queue.data ?? []).map((item) => (
                    <li key={item.note_id}>
                      <div className="row" style={{ justifyContent: "space-between" }}>
                        <button className="index-row" style={{ padding: 0, border: "none", width: "auto", textAlign: "left" }} onClick={() => navigate(`/notes/${item.note_id}`)}>
                          <span className="index-title">{item.title}</span>
                        </button>
                        {item.reviewed ? (
                          <span className={"pill " + (item.open_findings > 0 ? "warn" : "ok")}>
                            {item.open_findings > 0 ? `待处理 ${item.open_findings}` : "已审查"}
                          </span>
                        ) : (
                          <span className="pill">未审查</span>
                        )}
                      </div>
                    </li>
                  ))}
                  {queue.isSuccess && (queue.data ?? []).length === 0 && (
                    <li className="muted">没有检测到技术笔记（含代码块、技术标签或手动标记）。</li>
                  )}
                </ul>
              </div>
            ) : tab === "topics" ? (
              <ul className="list">
                {(topics.data ?? []).map((t) => (
                  <li key={t.id}>
                    <strong>{t.name}</strong>
                    <div className="muted">{t.summary}</div>
                    <div className="row" style={{ marginTop: 4 }}>
                      {t.note_ids.map((id) => (
                        <Link key={id} className="tag" to={`/notes/${id}`}>#{id}</Link>
                      ))}
                    </div>
                  </li>
                ))}
                {(topics.data ?? []).length === 0 && <li className="muted">还没有主题，去「模型与设置」或简报页触发主题重建。</li>}
              </ul>
            ) : (
              <>
                <div style={{ padding: 9 }}>
                  <input
                    className="mini-search"
                    placeholder="搜索标题或正文"
                    value={keyword}
                    onChange={(e) => setKeyword(e.target.value)}
                  />
                </div>
                <div className="index-rows">
                  {filtered.map((n) => (
                    <button
                      key={n.id}
                      className={"index-row" + (n.id === selectedId ? " is-active" : "")}
                      onClick={() => navigate(`/notes/${n.id}`)}
                    >
                      <span className="index-title">{n.title}</span>
                      <span className="index-sum">{n.body.slice(0, 80)}</span>
                    </button>
                  ))}
                  {filtered.length === 0 && <div className="muted" style={{ padding: 12 }}>没有匹配的笔记。</div>}
                </div>
              </>
            )}
          </aside>
          <div>
            {selectedId ? <NoteDetail noteId={selectedId} /> : <div className="reader panel muted">从左侧选一条笔记查看详情。</div>}
          </div>
        </div>
      </section>
    </div>
  );
}

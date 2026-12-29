import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { acceptDraft, fetchDrafts, rejectDraft, updateDraft } from "../api";

export default function DraftsPage() {
  const qc = useQueryClient();
  const drafts = useQuery({ queryKey: ["drafts"], queryFn: fetchDrafts });
  const accept = useMutation({
    mutationFn: acceptDraft,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts"] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
  const reject = useMutation({
    mutationFn: rejectDraft,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["drafts"] }),
  });
  const save = useMutation({
    mutationFn: ({ id, title, body }: { id: number; title: string; body: string }) =>
      updateDraft(id, { title, body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["drafts"] }),
  });

  return (
    <div className="page">
      <header className="topbar"><h1>草稿箱</h1></header>
      <section className="content page">
        {(drafts.data ?? []).map((d) => (
          <div key={d.id} className="panel">
            <div className="panel-head">
              <h2>{d.title}</h2>
              <div className="row">
                <button className="btn btn-primary" onClick={() => accept.mutate(d.id)}>确认入库</button>
                <button className="btn" onClick={() => reject.mutate(d.id)}>删除</button>
              </div>
            </div>
            <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <input
                className="mini-search"
                defaultValue={d.title}
                onBlur={(e) => save.mutate({ id: d.id, title: e.target.value, body: d.body })}
              />
              <textarea
                defaultValue={d.body}
                rows={8}
                style={{ width: "100%", fontFamily: "inherit", padding: 8, border: "1px solid var(--line-2)", borderRadius: 6 }}
                onBlur={(e) => save.mutate({ id: d.id, title: d.title, body: e.target.value })}
              />
              <div className="row">
                {d.tags.map((t) => <span key={t} className="tag">{t}</span>)}
                {d.source_note_id && <span className="muted mono">来源笔记 #{d.source_note_id}</span>}
              </div>
            </div>
          </div>
        ))}
        {(drafts.data ?? []).length === 0 && <p className="muted">没有待确认的草稿。</p>}
      </section>
    </div>
  );
}

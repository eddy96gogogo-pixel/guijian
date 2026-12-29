import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  draftFromFinding, fetchFindings, markTechNote, reviewNote, updateFinding,
} from "../api";

const KIND_LABEL: Record<string, string> = { gap: "漏洞", error: "错误", missing: "缺失" };
const SEVERITY_CLASS: Record<string, string> = { high: "err", medium: "warn", low: "" };

export default function ReviewBlock({ noteId }: { noteId: number }) {
  const qc = useQueryClient();
  const [reqs, setReqs] = useState<Record<number, string>>({});
  const findings = useQuery({ queryKey: ["findings", noteId], queryFn: () => fetchFindings(noteId) });
  const run = useMutation({
    mutationFn: () => reviewNote(noteId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => updateFinding(id, status),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const draft = useMutation({
    mutationFn: ({ id, req }: { id: number; req: string }) => draftFromFinding(id, req),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const mark = useMutation({
    mutationFn: (isTech: boolean) => markTechNote(noteId, isTech),
  });

  const list = (findings.data ?? []).filter((f) => f.status === "open");

  return (
    <div className="detail-block">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>技术审查</h3>
        <div className="row">
          <button className="btn" onClick={() => mark.mutate(true)}>标记为技术笔记</button>
          <button className="btn btn-primary" onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? "审查中…" : "审查"}
          </button>
        </div>
      </div>
      {run.error && <p className="muted">审查失败：{String(run.error)}</p>}
      {list.length === 0 && run.isSuccess && <p className="muted">未发现问题。</p>}
      {list.map((f) => (
        <div key={f.id} className="panel" style={{ padding: 10, marginTop: 8 }}>
          <div className="row">
            <span className={"pill " + (SEVERITY_CLASS[f.severity] ?? "")}>{KIND_LABEL[f.kind] ?? f.kind} · {f.severity}</span>
            <strong>{f.title}</strong>
            {f.needs_review === 1 && <span className="pill warn">建议人工复核</span>}
          </div>
          {f.detail && <p style={{ margin: "6px 0 0" }}>{f.detail}</p>}
          {f.suggestion && <p className="muted" style={{ margin: "4px 0 0" }}>建议：{f.suggestion}</p>}
          {f.evidence.length > 0 && (
            <div className="row" style={{ marginTop: 6 }}>
              {f.evidence.map((e, i) => (
                <span key={i} className="tag">证据：笔记 #{e.note_id}</span>
              ))}
            </div>
          )}
          <div className="row" style={{ marginTop: 8 }}>
            {f.kind === "missing" && (
              <>
                <input
                  className="mini-search"
                  style={{ flex: 1, minWidth: 160 }}
                  placeholder="补充要求（可选）"
                  value={reqs[f.id] ?? ""}
                  onChange={(e) => setReqs({ ...reqs, [f.id]: e.target.value })}
                />
                <button className="btn btn-primary" onClick={() => draft.mutate({ id: f.id, req: reqs[f.id] ?? "" })}>
                  生成笔记草稿
                </button>
              </>
            )}
            <button className="btn" onClick={() => setStatus.mutate({ id: f.id, status: "fixed" })}>标记已修复</button>
            <button className="btn" onClick={() => setStatus.mutate({ id: f.id, status: "ignored" })}>忽略</button>
          </div>
        </div>
      ))}
    </div>
  );
}

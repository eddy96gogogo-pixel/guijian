import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { decideApproval, fetchApprovals } from "../api";

const ACTION_LABEL: Record<string, string> = {
  merge_notes: "合并笔记",
  rewrite_note: "改写笔记",
  create_topic: "创建主题",
};

export default function ApprovalsPage() {
  const qc = useQueryClient();
  const pending = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => fetchApprovals("pending") });
  const decided = useQuery({ queryKey: ["approvals", "all"], queryFn: () => fetchApprovals() });
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: number; approve: boolean }) => decideApproval(id, approve),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["approvals"] }),
  });

  const open = pending.data ?? [];
  const history = (decided.data ?? []).filter((a) => a.status !== "pending").slice(0, 20);

  return (
    <div className="page">
      <header className="topbar"><h1>审批</h1></header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head"><h2>待审批写操作</h2></div>
          <ul className="list">
            {open.map((a) => (
              <li key={a.id}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <div>
                    <strong>{ACTION_LABEL[a.action] ?? a.action}</strong>
                    <pre className="mono muted" style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>
                      {JSON.stringify(a.payload, null, 2)}
                    </pre>
                  </div>
                  <div className="row">
                    <button className="btn btn-primary" onClick={() => decide.mutate({ id: a.id, approve: true })}>批准</button>
                    <button className="btn" onClick={() => decide.mutate({ id: a.id, approve: false })}>拒绝</button>
                  </div>
                </div>
              </li>
            ))}
            {open.length === 0 && <li className="muted">没有待审批项。</li>}
          </ul>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>最近处理记录</h2></div>
          <ul className="list">
            {history.map((a) => (
              <li key={a.id}>
                <span>{ACTION_LABEL[a.action] ?? a.action}</span>{" "}
                <span className={"pill " + (a.status === "approved" ? "ok" : "err")}>
                  {a.status === "approved" ? "已批准" : "已拒绝"}
                </span>
              </li>
            ))}
            {history.length === 0 && <li className="muted">暂无记录。</li>}
          </ul>
        </div>
      </section>
    </div>
  );
}

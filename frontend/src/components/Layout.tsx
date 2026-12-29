import { NavLink, Outlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchStatus } from "../api";

const NAV = [
  { group: "工作台", items: [
    { to: "/", label: "工作台", end: true },
    { to: "/notes", label: "笔记库" },
    { to: "/todos", label: "待办" },
    { to: "/drafts", label: "草稿箱" },
    { to: "/approvals", label: "审批" },
  ]},
  { group: "智能", items: [
    { to: "/ask", label: "对话" },
    { to: "/brief", label: "简报" },
  ]},
  { group: "系统", items: [
    { to: "/settings", label: "模型与设置" },
    { to: "/about", label: "产品全景" },
  ]},
];

export default function Layout() {
  const { data: status, error } = useQuery({ queryKey: ["status"], queryFn: fetchStatus });

  return (
    <div className="app">
      <aside className="side">
        <div className="brand">
          <span className="mark"><i /><i /><i /><i /></span>
          <div>
            <div className="brand-name">归笺</div>
            <div className="brand-sub">GUIJIAN</div>
          </div>
        </div>
        <nav className="nav">
          {NAV.map((g) => (
            <div key={g.group} className="nav-group">
              <div className="nav-label">{g.group}</div>
              {g.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => "nav-item" + (isActive ? " is-active" : "")}
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <div className="svc">
            <span className={status ? "svc-dot ok" : "svc-dot"} />
            {status ? "本地服务 · 已连接" : error ? "本地服务 · 未连接" : "本地服务 · 连接中"}
          </div>
          <div className="svc-note">
            {status ? `${status.host}:${status.port} · v${status.version}` : "127.0.0.1:8787"}
          </div>
        </div>
      </aside>
      <main className="workspace">
        <Outlet />
      </main>
    </div>
  );
}

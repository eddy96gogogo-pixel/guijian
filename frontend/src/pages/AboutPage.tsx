export default function AboutPage() {
  const agents = [
    ["LibrarianAgent", "v1 核心", "主题页、相关笔记、去重合并建议、摘要归纳"],
    ["CaptureAgent", "理解", "语音、文字、图片入库时整理成结构化笔记，抽取待办，关联旧笔记"],
    ["QueryAgent", "检索", "多步工具调用，回答带引用与音频时间点"],
    ["ProactiveAgent", "主动", "每日简报、每周复盘、遗漏提醒、偶遇回顾"],
    ["ComposerAgent", "产出", "v1 只产出每周复盘与主题总结"],
    ["Human-in-the-loop", "守门", "写操作走审批，可撤销，原文可核对"],
  ];

  return (
    <div className="page">
      <header className="topbar"><h1>产品全景</h1></header>
      <section className="content page">
        <p className="page-sub">
          给「笔记很多但不整理」的个人用户，在本地把 Markdown 笔记库和日常语音笔记整理成可检索、有关联、能回顾的知识体系。
        </p>
        <div className="grid-2">
          {agents.map(([name, role, desc]) => (
            <div key={name} className="panel">
              <div className="panel-head">
                <h2>{name}</h2>
                <span className="pill">{role}</span>
              </div>
              <div className="panel-body">{desc}</div>
            </div>
          ))}
        </div>
        <div className="panel">
          <div className="panel-head"><h2>技术边界</h2></div>
          <div className="panel-body">
            <p style={{ marginTop: 0 }}>本地 Web 服务 · React + Vite · FastAPI · SQLite（FTS5）· LangGraph · 本地 CPU 模型 / 自部署 / 云 API 三档可切换。</p>
            <p className="muted" style={{ marginBottom: 0 }}>
              v1 不做：多用户、多端同步、手机端 / PWA、Word / PDF 导入、实时语音对话、WebDAV、MCP 对外集成。
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}

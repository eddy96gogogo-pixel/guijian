import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addHotWord, addSource, backupNow, exportNotes, fetchHardware, fetchHotWords, fetchLocalModels,
  fetchModelSettings, fetchRealtimeSettings, fetchSchedule, fetchSources, fetchVoiceRealtimeStatus,
  probeModel, putModelConfig, putRealtimeSettings, putRoute, putRuntimeSettings, putSchedule,
  removeHotWord, syncSource,
} from "../api";

const CAP_LABEL: Record<string, string> = {
  asr: "ASR 语音识别", llm: "LLM 整理与问答", embedding: "Embedding 向量",
  tts: "TTS 语音合成", ocr: "OCR 图片文字",
};
const KIND_LABEL: Record<string, string> = {
  builtin_local: "内置本地模型", openai_compat: "自部署（OpenAI 兼容）", cloud: "云厂商 API",
};

function ModelRow({ entry, onSaved }: { entry: { capability: string; kind: string; base_url: string | null; model: string | null; has_api_key: boolean; profile: { supports_stream: boolean; supports_json: boolean; supports_tools: boolean; embedding_dim: number | null; checked_at: string } | null }; onSaved: () => void }) {
  const [kind, setKind] = useState(entry.kind);
  const [baseUrl, setBaseUrl] = useState(entry.base_url ?? "");
  const [model, setModel] = useState(entry.model ?? "");
  const [apiKey, setApiKey] = useState("");
  const [probeResult, setProbeResult] = useState<string | null>(null);

  useEffect(() => {
    setKind(entry.kind);
    setBaseUrl(entry.base_url ?? "");
    setModel(entry.model ?? "");
  }, [entry.capability, entry.kind, entry.base_url, entry.model]);

  const save = useMutation({
    mutationFn: () => putModelConfig(entry.capability, {
      kind,
      base_url: kind === "builtin_local" ? null : baseUrl || null,
      model: kind === "builtin_local" ? null : model || null,
      api_key: apiKey || null,
    }),
    onSuccess: () => { setApiKey(""); onSaved(); },
  });
  const probe = useMutation({
    mutationFn: () => probeModel({ capability: entry.capability, base_url: baseUrl || undefined, model: model || undefined, api_key: apiKey || undefined }),
    onSuccess: (res) => {
      if (res.ok) {
        const parts = [];
        if (res.supports_stream) parts.push("流式");
        if (res.supports_json) parts.push("JSON");
        if (res.supports_tools) parts.push("工具调用");
        if (res.embedding_dim) parts.push(`向量维度 ${res.embedding_dim}`);
        setProbeResult("测试连接成功：" + (parts.join(" / ") || "仅连通"));
      } else {
        setProbeResult("测试连接失败：" + (res.error ?? "未知错误"));
      }
      onSaved();
    },
  });

  const profile = entry.profile;
  return (
    <li>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span><strong>{CAP_LABEL[entry.capability] ?? entry.capability}</strong> · {KIND_LABEL[entry.kind] ?? entry.kind}</span>
        {profile ? (
          <span className="pill ok">已探测 {profile.checked_at.slice(0, 10)}</span>
        ) : (
          <span className="pill">未探测</span>
        )}
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <select value={kind} onChange={(e) => setKind(e.target.value)} className="mini-search" style={{ width: 170 }}>
          <option value="builtin_local">内置本地模型</option>
          <option value="openai_compat">自部署（OpenAI 兼容）</option>
          <option value="cloud">云厂商 API</option>
        </select>
        {kind !== "builtin_local" && (
          <>
            <input className="mini-search" style={{ flex: 1, minWidth: 200 }} placeholder="base_url，如 https://api.example.com/v1" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
            <input className="mini-search" style={{ width: 150 }} placeholder="模型名" value={model} onChange={(e) => setModel(e.target.value)} />
            <input className="mini-search" style={{ width: 140 }} placeholder="API Key（可选）" value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
          </>
        )}
        <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>保存</button>
        {kind !== "builtin_local" && (
          <button className="btn" onClick={() => probe.mutate()} disabled={probe.isPending || !baseUrl}>测试连接</button>
        )}
      </div>
      {save.error && <p className="muted">保存失败：{String(save.error)}</p>}
      {probeResult && <p className="muted">{probeResult}</p>}
    </li>
  );
}

export default function SettingsPage() {
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["sources"], queryFn: fetchSources });
  const hotWords = useQuery({ queryKey: ["hot-words"], queryFn: fetchHotWords });
  const models = useQuery({ queryKey: ["models"], queryFn: fetchModelSettings });
  const hardware = useQuery({ queryKey: ["hardware"], queryFn: fetchHardware });
  const realtime = useQuery({ queryKey: ["voice-realtime"], queryFn: fetchVoiceRealtimeStatus });
  const localModels = useQuery({ queryKey: ["local-models"], queryFn: fetchLocalModels });
  const schedule = useQuery({ queryKey: ["schedule"], queryFn: fetchSchedule });
  const rtSettings = useQuery({ queryKey: ["realtime-settings"], queryFn: fetchRealtimeSettings });
  const [rtProvider, setRtProvider] = useState("batch");
  const [rtTransport, setRtTransport] = useState("ws");
  const [rtSelfHosted, setRtSelfHosted] = useState("");
  const [rtCloudEndpoint, setRtCloudEndpoint] = useState("");
  const [rtCloudModel, setRtCloudModel] = useState("");
  const [rtCloudKey, setRtCloudKey] = useState("");
  const [rtSaved, setRtSaved] = useState<string | null>(null);
  const [path, setPath] = useState("");
  const [word, setWord] = useState("");
  const [budget, setBudget] = useState("");
  const [exportPath, setExportPath] = useState("");
  const [dataMsg, setDataMsg] = useState<string | null>(null);

  useEffect(() => {
    if (models.data?.monthly_budget != null) setBudget(String(models.data.monthly_budget));
  }, [models.data?.monthly_budget]);

  useEffect(() => {
    if (!rtSettings.data) return;
    setRtProvider(rtSettings.data.provider);
    setRtTransport(rtSettings.data.transport);
    setRtSelfHosted(rtSettings.data.self_hosted_endpoint ?? "");
    setRtCloudEndpoint(rtSettings.data.cloud_endpoint ?? "");
    setRtCloudModel(rtSettings.data.cloud_model ?? "");
  }, [rtSettings.data]);

  const saveRealtime = useMutation({
    mutationFn: () =>
      putRealtimeSettings({
        provider: rtProvider,
        transport: rtTransport,
        self_hosted_endpoint: rtSelfHosted,
        cloud_endpoint: rtCloudEndpoint,
        cloud_model: rtCloudModel,
        ...(rtCloudKey ? { cloud_api_key: rtCloudKey } : {}),
      }),
    onSuccess: () => {
      setRtCloudKey("");
      setRtSaved("已保存");
      qc.invalidateQueries({ queryKey: ["realtime-settings"] });
    },
    onError: (e) => setRtSaved("保存失败：" + String(e)),
  });

  const add = useMutation({
    mutationFn: (p: string) => addSource(p),
    onSuccess: () => {
      setPath("");
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
  const sync = useMutation({
    mutationFn: (id: number) => syncSource(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
  const addWord = useMutation({
    mutationFn: (w: string) => addHotWord(w),
    onSuccess: () => { setWord(""); qc.invalidateQueries({ queryKey: ["hot-words"] }); },
  });
  const delWord = useMutation({
    mutationFn: (w: string) => removeHotWord(w),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["hot-words"] }),
  });
  const saveRuntime = useMutation({
    mutationFn: (body: { tier?: string; allow_external?: boolean; monthly_budget?: number }) => putRuntimeSettings(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["models"] });
      qc.invalidateQueries({ queryKey: ["voice-realtime"] });
    },
  });
  const saveRoute = useMutation({
    mutationFn: ({ taskClass, route }: { taskClass: string; route: string }) => putRoute(taskClass, route),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["models"] }),
  });
  const saveSchedule = useMutation({
    mutationFn: putSchedule,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["schedule"] }),
  });
  const doExport = useMutation({
    mutationFn: (p: string) => exportNotes(p),
    onSuccess: (res) => setDataMsg(`已导出 ${res.exported} 篇到 ${res.path}`),
    onError: (e) => setDataMsg(`导出失败：${String(e)}`),
  });
  const doBackup = useMutation({
    mutationFn: (p: string) => backupNow(p),
    onSuccess: (res) => setDataMsg(`已备份 ${res.notes_exported} 篇到 ${res.path}`),
    onError: (e) => setDataMsg(`备份失败：${String(e)}`),
  });

  const m = models.data;
  return (
    <div className="page">
      <header className="topbar"><h1>模型与设置</h1></header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head"><h2>运行状态</h2></div>
          <div className="panel-body">
            <ul className="kv">
              <li><span className="k">运行档位</span><span>{m?.tier ?? "local"}（本地 / 混合 / 云端）</span></li>
              <li><span className="k">允许外发</span><span>{m?.allow_external ? "开启" : "关闭"}</span></li>
              <li><span className="k">模型就绪</span><span>{m?.runtime_ready ? "是" : "否"}</span></li>
              {m && !m.runtime_ready && <li><span className="k">原因</span><span>{m.blocking_reason}</span></li>}
              <li><span className="k">本月用量</span><span>¥{m?.month_spend?.toFixed(2) ?? "0.00"}{m?.monthly_budget != null ? ` / ¥${m.monthly_budget}` : ""}</span></li>
            </ul>
            <div className="row" style={{ marginTop: 8 }}>
              <select className="mini-search" style={{ width: 120 }} value={m?.tier ?? "local"} onChange={(e) => saveRuntime.mutate({ tier: e.target.value })}>
                <option value="local">全本地</option>
                <option value="hybrid">混合</option>
                <option value="cloud">全云</option>
              </select>
              <label className="row" style={{ gap: 4 }}>
                <input type="checkbox" checked={m?.allow_external ?? false} onChange={(e) => saveRuntime.mutate({ allow_external: e.target.checked })} />
                允许向外部模型服务发送笔记内容
              </label>
              <input className="mini-search" style={{ width: 110 }} placeholder="月度预算" value={budget} onChange={(e) => setBudget(e.target.value)} />
              <button className="btn" onClick={() => saveRuntime.mutate({ monthly_budget: Number(budget) || 0 })}>保存预算</button>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>能力配置</h2></div>
          <ul className="list">
            {(m?.configs ?? []).map((c) => (
              <ModelRow key={c.capability} entry={c} onSaved={() => { qc.invalidateQueries({ queryKey: ["models"] }); qc.invalidateQueries({ queryKey: ["voice-realtime"] }); }} />
            ))}
          </ul>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>本地模型与硬件</h2></div>
          <div className="panel-body">
            {hardware.data && (
              <>
                <ul className="kv">
                  <li><span className="k">CPU 架构</span><span>{hardware.data.arch}</span></li>
                  <li><span className="k">指令集</span><span>AVX2 {hardware.data.avx2 ? "✓" : "—"} / AVX512 {hardware.data.avx512 ? "✓" : "—"}</span></li>
                  <li><span className="k">内存 / 磁盘</span><span>{hardware.data.memory_gb} GB / {hardware.data.disk_free_gb} GB 可用</span></li>
                </ul>
                <p className="muted" style={{ marginBottom: 0 }}>推荐模型：{hardware.data.recommended.map((r) => r.name).join("、") || "无"}</p>
              </>
            )}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>任务路由</h2></div>
          <div className="panel-body">
            <div className="row">
              <span>轻任务（单条整理）：</span>
              <select className="mini-search" style={{ width: 130 }} value={m?.routes?.light ?? "default"}
                onChange={(e) => saveRoute.mutate({ taskClass: "light", route: e.target.value })}>
                <option value="default">跟随默认（本地）</option>
                <option value="local">强制本地</option>
                <option value="configured">当前配置</option>
              </select>
              <span>重任务（归纳/问答/周报）：</span>
              <select className="mini-search" style={{ width: 130 }} value={m?.routes?.heavy ?? "default"}
                onChange={(e) => saveRoute.mutate({ taskClass: "heavy", route: e.target.value })}>
                <option value="default">跟随档位</option>
                <option value="local">强制本地</option>
                <option value="configured">当前配置</option>
              </select>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>定时任务</h2></div>
          <div className="panel-body">
            {schedule.data && (
              <ul className="kv">
                <li>
                  <span className="k">每日简报</span>
                  <span className="row">
                    <label className="row" style={{ gap: 4 }}>
                      <input type="checkbox" checked={schedule.data.daily_enabled}
                        onChange={(e) => saveSchedule.mutate({ daily_enabled: e.target.checked })} />
                      开启
                    </label>
                    <input className="mini-search" style={{ width: 80 }} value={schedule.data.daily_time}
                      onChange={(e) => saveSchedule.mutate({ daily_time: e.target.value })} />
                  </span>
                </li>
                <li>
                  <span className="k">每周复盘</span>
                  <span className="row">
                    <label className="row" style={{ gap: 4 }}>
                      <input type="checkbox" checked={schedule.data.weekly_enabled}
                        onChange={(e) => saveSchedule.mutate({ weekly_enabled: e.target.checked })} />
                      开启
                    </label>
                    <input className="mini-search" style={{ width: 80 }} value={schedule.data.weekly_time}
                      onChange={(e) => saveSchedule.mutate({ weekly_time: e.target.value })} />
                  </span>
                </li>
                <li><span className="k">上次每日 / 每周</span><span>{schedule.data.last_daily || "—"} / {schedule.data.last_weekly || "—"}</span></li>
              </ul>
            )}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>数据与备份</h2></div>
          <div className="panel-body">
            <div className="row">
              <input className="mini-search" style={{ flex: 1, minWidth: 240 }} placeholder="/Users/you/shiyu-export（绝对路径）"
                value={exportPath} onChange={(e) => setExportPath(e.target.value)} />
              <button className="btn" disabled={!exportPath.trim()} onClick={() => doExport.mutate(exportPath.trim())}>导出 Markdown</button>
              <button className="btn" disabled={!exportPath.trim()} onClick={() => doBackup.mutate(exportPath.trim())}>立即备份</button>
            </div>
            {dataMsg && <p className="muted" style={{ marginBottom: 0 }}>{dataMsg}</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>本地模型文件</h2></div>
          <div className="panel-body">
            {localModels.data && (
              <>
                <ul className="kv">
                  <li><span className="k">llama-server</span><span>{localModels.data.llama_server.exists ? "已就位" : "未放入"}</span></li>
                  <li><span className="k">Qwen3-4B GGUF</span><span>{localModels.data.model.exists ? "已就位" : "未放入"}</span></li>
                  <li><span className="k">目录</span><span className="mono">{localModels.data.dir}</span></li>
                </ul>
                <p className="muted" style={{ marginBottom: 0 }}>
                  离线使用内置 CPU 模型时，把 llama-server 可执行文件与 qwen3-4b-instruct-q4.gguf 放到上面的目录即可。
                </p>
              </>
            )}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>Markdown 接入（只读）</h2></div>
          <div className="panel-body">
            <div className="row">
              <input
                className="mini-search"
                style={{ flex: 1, minWidth: 260 }}
                placeholder="/Users/you/notes 或 Obsidian vault 路径"
                value={path}
                onChange={(e) => setPath(e.target.value)}
              />
              <button className="btn btn-primary" onClick={() => path.trim() && add.mutate(path.trim())}>接入</button>
            </div>
            {add.error && <p className="muted">接入失败：{String(add.error)}</p>}
            <ul className="list" style={{ marginTop: 10 }}>
              {(sources.data ?? []).map((s) => (
                <li key={s.id}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="mono">{s.path}</span>
                    <button className="btn" onClick={() => sync.mutate(s.id)}>同步</button>
                  </div>
                </li>
              ))}
              {(sources.data ?? []).length === 0 && <li className="muted">还没有接入任何文件夹。</li>}
            </ul>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>热词词典</h2></div>
          <div className="panel-body">
            <div className="row">
              <input className="mini-search" placeholder="添加热词，如：支付回调" value={word} onChange={(e) => setWord(e.target.value)} />
              <button className="btn" onClick={() => word.trim() && addWord.mutate(word.trim())}>添加</button>
            </div>
            <div className="row" style={{ marginTop: 8 }}>
              {(hotWords.data ?? []).map((w) => (
                <button key={w} className="tag" onClick={() => delWord.mutate(w)} title="点击删除">{w} ×</button>
              ))}
              {(hotWords.data ?? []).length === 0 && <span className="muted">暂无热词。</span>}
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>实时语音链路</h2></div>
          <div className="panel-body">
            <ul className="kv">
              <li>
                <span className="k">传输方式</span>
                <span className="row">
                  <select className="mini-search" style={{ width: 170 }} value={rtTransport} onChange={(e) => setRtTransport(e.target.value)}>
                    <option value="ws">WebSocket（默认）</option>
                    <option value="webrtc" disabled={rtSettings.data?.webrtc_available === false}>WebRTC（低延迟、抗弱网）</option>
                  </select>
                </span>
              </li>
              <li>
                <span className="k">流式 ASR 来源</span>
                <span className="row">
                  <select className="mini-search" style={{ width: 190 }} value={rtProvider} onChange={(e) => setRtProvider(e.target.value)}>
                    <option value="batch">整句转写（兜底）</option>
                    <option value="self_hosted">自部署流式 ASR</option>
                    <option value="cloud">云实时 ASR</option>
                  </select>
                </span>
              </li>
              {rtProvider === "self_hosted" && (
                <li>
                  <span className="k">流式 ASR 网关地址</span>
                  <input className="mini-search" style={{ width: 320 }} placeholder="ws://127.0.0.1:9999/asr" value={rtSelfHosted} onChange={(e) => setRtSelfHosted(e.target.value)} />
                </li>
              )}
              {rtProvider === "cloud" && (
                <>
                  <li>
                    <span className="k">云实时端点</span>
                    <input className="mini-search" style={{ width: 320 }} placeholder="wss://api.openai.com/v1/realtime" value={rtCloudEndpoint} onChange={(e) => setRtCloudEndpoint(e.target.value)} />
                  </li>
                  <li>
                    <span className="k">模型</span>
                    <input className="mini-search" style={{ width: 220 }} placeholder="gpt-4o-transcribe" value={rtCloudModel} onChange={(e) => setRtCloudModel(e.target.value)} />
                  </li>
                  <li>
                    <span className="k">API Key {rtSettings.data?.has_cloud_api_key ? "（已保存，留空不改）" : ""}</span>
                    <input className="mini-search" style={{ width: 260 }} type="password" placeholder="sk-..." value={rtCloudKey} onChange={(e) => setRtCloudKey(e.target.value)} />
                  </li>
                </>
              )}
            </ul>
            <div className="row" style={{ marginTop: 8 }}>
              <button className="btn btn-primary" onClick={() => saveRealtime.mutate()} disabled={saveRealtime.isPending}>保存实时语音设置</button>
              {rtSaved && <span className="muted">{rtSaved}</span>}
            </div>
            <p className="muted" style={{ marginBottom: 0, marginTop: 6, fontSize: 12 }}>
              需要「ASR 就绪 + TTS 就绪」；云实时 ASR 还需要开启「允许外发」。WebRTC 使用浏览器原生音频处理与 UDP 传输。
            </p>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>语音实时对话</h2></div>
          <div className="panel-body">
            <ul className="kv">
              <li><span className="k">可用性</span><span>{realtime.data?.available ? "可用" : "不可用"}</span></li>
              {realtime.data && !realtime.data.available && <li><span className="k">原因</span><span>{realtime.data.reason}</span></li>}
            </ul>
          </div>
        </div>
      </section>
    </div>
  );
}

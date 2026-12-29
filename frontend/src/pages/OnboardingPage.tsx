import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { addSource, fastOrganize, uploadVoice } from "../api";

export default function OnboardingPage() {
  const navigate = useNavigate();
  const [step, setStep] = useState(1);
  const [path, setPath] = useState("");
  const [message, setMessage] = useState("");

  const add = useMutation({
    mutationFn: (p: string) => addSource(p),
    onSuccess: (res) => {
      setMessage(`已扫描 ${res.sync.added} 条笔记`);
      setStep(3);
    },
    onError: (err) => setMessage(`接入失败：${String(err)}`),
  });

  const organize = useMutation({
    mutationFn: () => fastOrganize(),
    onSuccess: (res) => {
      setMessage(`已索引 ${res.notes_indexed} 条笔记 / ${res.chunks_indexed} 个片段`);
      setStep(4);
    },
    onError: (err) => setMessage(`整理失败：${String(err)}`),
  });

  const voice = useMutation({
    mutationFn: (f: File) => uploadVoice(f),
    onSuccess: () => {
      setMessage("语音链路正常");
      setStep(5);
    },
    onError: (err) => setMessage(`录音测试失败：${String(err)}`),
  });

  return (
    <div className="app" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}>
      <main className="workspace">
        <header className="topbar"><h1>首次启动向导 · 第 {step} / 5 步</h1></header>
        <section className="content">
          <div className="panel" style={{ maxWidth: 720, margin: "0 auto" }}>
            <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {step === 1 && (
                <>
                  <h2 className="page-title">选择 Markdown 笔记文件夹</h2>
                  <p className="page-sub">只读接入，不会修改原文件；也可以先跳过，之后在「模型与设置」里再接。</p>
                  <input
                    className="mini-search"
                    placeholder="/Users/you/notes"
                    value={path}
                    onChange={(e) => setPath(e.target.value)}
                  />
                  <div className="row">
                    <button className="btn btn-primary" onClick={() => setStep(2)}>下一步</button>
                    <button className="btn" onClick={() => setStep(5)}>先跳过</button>
                  </div>
                </>
              )}
              {step === 2 && (
                <>
                  <h2 className="page-title">接入并扫描</h2>
                  <p className="mono muted">{path || "（未填写路径）"}</p>
                  <div className="row">
                    <button className="btn btn-primary" disabled={!path.trim() || add.isPending} onClick={() => add.mutate(path.trim())}>
                      接入
                    </button>
                    <button className="btn" onClick={() => setStep(1)}>返回</button>
                  </div>
                </>
              )}
              {step === 3 && (
                <>
                  <h2 className="page-title">选择整理方式</h2>
                  <p className="page-sub">快速整理：全文索引 + 向量化 + 双链解析，不调用 LLM，几秒完成。</p>
                  <div className="row">
                    <button className="btn btn-primary" disabled={organize.isPending} onClick={() => organize.mutate()}>
                      开始快速整理
                    </button>
                    <button className="btn" onClick={() => setStep(4)}>跳过整理</button>
                  </div>
                </>
              )}
              {step === 4 && (
                <>
                  <h2 className="page-title">录一段示例语音</h2>
                  <p className="page-sub">验证「录音 → 转写 → 整理 → 回放」整条链路；也可以跳过。</p>
                  <label className="btn">
                    选择音频文件测试
                    <input
                      type="file"
                      accept="audio/*"
                      hidden
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) voice.mutate(f);
                      }}
                    />
                  </label>
                  <div className="row">
                    <button className="btn" onClick={() => setStep(5)}>跳过</button>
                  </div>
                </>
              )}
              {step === 5 && (
                <>
                  <h2 className="page-title">准备就绪</h2>
                  <p className="page-sub">进入工作台，开始整理你的笔记。</p>
                  <button className="btn btn-primary" onClick={() => navigate("/")}>进入工作台</button>
                </>
              )}
              {message && <p className="muted">{message}</p>}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

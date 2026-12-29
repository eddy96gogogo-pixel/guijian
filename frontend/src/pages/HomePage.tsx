import { useCallback, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  captureText, deepOrganize, fastOrganize, fetchJobs, fetchNotes, fetchTodos, uploadImage, uploadVoice,
} from "../api";
import { formatClock } from "../lib/format";
import { useRecorder } from "../lib/recorder";

export default function HomePage() {
  const qc = useQueryClient();
  const notes = useQuery({ queryKey: ["notes"], queryFn: fetchNotes });
  const todos = useQuery({ queryKey: ["todos"], queryFn: fetchTodos });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: fetchJobs });

  const fast = useMutation({
    mutationFn: () => fastOrganize(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const deep = useMutation({ mutationFn: deepOrganize, onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }) });
  const imageUp = useMutation({
    mutationFn: (f: File) => uploadImage(f),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
  const [quickMsg, setQuickMsg] = useState<string | null>(null);
  const onRecordDone = useCallback(
    (file: File) => {
      setQuickMsg("录音已生成，转写中…");
      uploadVoice(file, true)
        .then((res) => {
          setQuickMsg(`转写完成：${res.segment_count} 段`);
          qc.invalidateQueries({ queryKey: ["notes"] });
        })
        .catch((e) => setQuickMsg(`上传失败：${String(e)}`));
    },
    [qc]
  );
  const recorder = useRecorder(onRecordDone);

  const noteCount = notes.data?.length ?? 0;
  const openTodos = (todos.data ?? []).filter((t) => !t.done);
  const lastJob = (jobs.data ?? []).find((j) => j.kind === "deep_organize");

  return (
    <div className="page">
      <header className="topbar">
        <h1>工作台</h1>
        <div className="topbar-right">
          <span className="mode-pill">本地 · CPU 模型</span>
        </div>
      </header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head"><h2>存量整理</h2></div>
          <div className="panel-body">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span>已接入笔记 <strong>{noteCount}</strong> 条</span>
              <div className="row">
                <button className="btn btn-primary" onClick={() => fast.mutate()}>快速整理</button>
                <button className="btn" onClick={() => deep.mutate()}>深度整理</button>
              </div>
            </div>
            {fast.data && (
              <p className="muted">已索引 {fast.data.notes_indexed} 条笔记、{fast.data.chunks_indexed} 个片段，解析 {fast.data.links_resolved} 条双链。</p>
            )}
            {lastJob && (
              <p className="muted">深度整理任务 #{lastJob.id}：{lastJob.status}（{lastJob.progress}/{lastJob.total}）</p>
            )}
          </div>
        </div>

        <div className="grid-2">
          <div className="panel">
            <div className="panel-head">
              <h2>最近笔记</h2>
              <Link className="link" to="/notes">全部 →</Link>
            </div>
            <ul className="list">
              {(notes.data ?? []).slice(0, 6).map((n) => (
                <li key={n.id}>
                  <Link to={`/notes/${n.id}`}>
                    <span className="index-title">{n.title}</span>
                    <span className="index-sum">{n.body.slice(0, 60)}</span>
                  </Link>
                </li>
              ))}
              {noteCount === 0 && <li className="muted">还没有笔记，去「模型与设置」接入 Markdown 文件夹。</li>}
            </ul>
          </div>
          <div className="panel">
            <div className="panel-head"><h2>今日待办</h2></div>
            <ul className="list">
              {openTodos.slice(0, 5).map((t) => (
                <li key={t.id}>
                  <span>{t.text}</span>
                  {t.due && <span className="pill warn" style={{ marginLeft: 8 }}>{t.due}</span>}
                </li>
              ))}
              {openTodos.length === 0 && <li className="muted">暂无待办。</li>}
            </ul>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>快速记录</h2></div>
          <div className="panel-body row">
            <input
              id="quick-note"
              className="mini-search"
              placeholder="记一句，回车整理入库"
              style={{ flex: 1, minWidth: 240 }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  const input = e.currentTarget;
                  const text = input.value.trim();
                  if (text) {
                    captureText(text).then(() => {
                      input.value = "";
                      qc.invalidateQueries({ queryKey: ["notes"] });
                    });
                  }
                }
              }}
            />
            <button
              className={"btn" + (recorder.recording ? " btn-primary" : "")}
              onClick={() => (recorder.recording ? recorder.stop() : recorder.start())}
            >
              {recorder.recording ? `停止录音 ${formatClock(recorder.seconds)}` : "开始录音"}
            </button>
            <label className="btn">
              上传音频
              <input
                type="file"
                accept="audio/*"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) uploadVoice(f, true).then(() => qc.invalidateQueries({ queryKey: ["notes"] }));
                }}
              />
            </label>
            <label className="btn">
              上传图片
              <input
                type="file"
                accept="image/*"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) imageUp.mutate(f);
                }}
              />
            </label>
            {quickMsg && <span className="muted">{quickMsg}</span>}
          </div>
        </div>
      </section>
    </div>
  );
}

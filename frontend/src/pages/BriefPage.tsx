import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchApprovals, fetchBrief, generateDailyBrief, generateWeeklyBrief, rebuildTopics } from "../api";
import { useTtsPlayer } from "../lib/tts";

export default function BriefPage() {
  const qc = useQueryClient();
  const daily = useQuery({ queryKey: ["brief", "daily"], queryFn: () => fetchBrief("daily"), retry: false });
  const weekly = useQuery({ queryKey: ["brief", "weekly"], queryFn: () => fetchBrief("weekly"), retry: false });
  const approvals = useQuery({ queryKey: ["approvals"], queryFn: () => fetchApprovals("pending") });

  const runDaily = useMutation({ mutationFn: generateDailyBrief, onSuccess: () => qc.invalidateQueries({ queryKey: ["brief"] }) });
  const runWeekly = useMutation({ mutationFn: generateWeeklyBrief, onSuccess: () => qc.invalidateQueries({ queryKey: ["brief"] }) });
  const runTopics = useMutation({ mutationFn: rebuildTopics, onSuccess: () => qc.invalidateQueries({ queryKey: ["topics"] }) });
  const tts = useTtsPlayer();
  const [playingKey, setPlayingKey] = useState<string | null>(null);

  useEffect(() => {
    if (!tts.playing) setPlayingKey(null);
  }, [tts.playing]);

  const togglePlay = (key: string, text: string) => {
    if (playingKey === key) {
      tts.stop();
      setPlayingKey(null);
      return;
    }
    tts.play(text);
    setPlayingKey(key);
  };

  return (
    <div className="page">
      <header className="topbar"><h1>简报</h1></header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head">
            <h2>每日简报</h2>
            <div className="row">
              <button
                className="btn"
                disabled={!daily.data}
                onClick={() => togglePlay("daily", daily.data?.content ?? "")}
              >
                {playingKey === "daily" ? "停止" : "朗读"}
              </button>
              <button className="btn" onClick={() => runDaily.mutate()}>生成</button>
            </div>
          </div>
          <div className="panel-body">
            {daily.data ? <p style={{ margin: 0 }}>{daily.data.content}</p> : <p className="muted" style={{ margin: 0 }}>尚未生成。</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2>每周复盘草稿</h2>
            <div className="row">
              <button
                className="btn"
                disabled={!weekly.data}
                onClick={() => togglePlay("weekly", weekly.data?.content ?? "")}
              >
                {playingKey === "weekly" ? "停止" : "朗读"}
              </button>
              <button className="btn" onClick={() => runWeekly.mutate()}>生成</button>
            </div>
          </div>
          <div className="panel-body">
            {weekly.data ? <pre style={{ whiteSpace: "pre-wrap", margin: 0 }}>{weekly.data.content}</pre> : <p className="muted" style={{ margin: 0 }}>尚未生成。</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2>主题重建与待审批</h2>
            <button className="btn" onClick={() => runTopics.mutate()}>重建主题</button>
          </div>
          <div className="panel-body">
            <p className="muted" style={{ marginTop: 0 }}>待审批写操作：{(approvals.data ?? []).length} 项</p>
          </div>
        </div>
      </section>
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { audioUrl, fetchNote, fetchTranscript, updateTranscript, type TranscriptSegment } from "../api";
import { activeSegmentIndex } from "../lib/highlight";
import { formatClock, formatDate } from "../lib/format";
import { useTtsPlayer } from "../lib/tts";
import ReviewBlock from "./ReviewBlock";

export default function NoteDetail({ noteId }: { noteId: number }) {
  const note = useQuery({ queryKey: ["note", noteId], queryFn: () => fetchNote(noteId) });
  const transcript = useQuery({
    queryKey: ["transcript", noteId],
    queryFn: () => fetchTranscript(noteId),
    enabled: note.data?.note_type === "voice",
    retry: false,
  });
  const qc = useQueryClient();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [editing, setEditing] = useState(false);
  const [drafts, setDrafts] = useState<string[]>([]);
  const tts = useTtsPlayer();
  const saveTranscript = useMutation({
    mutationFn: (texts: string[]) => updateTranscript(noteId, texts),
    onSuccess: () => {
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["transcript", noteId] });
      qc.invalidateQueries({ queryKey: ["note", noteId] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });

  useEffect(() => {
    setCurrentTime(0);
    setEditing(false);
  }, [noteId]);

  if (note.isLoading) return <div className="reader muted">加载中…</div>;
  if (note.error || !note.data) return <div className="reader muted">笔记不存在</div>;
  const n = note.data;
  const segments: TranscriptSegment[] = transcript.data?.segments ?? [];
  const activeIdx = activeSegmentIndex(segments, currentTime);
  const duration = segments.length ? segments[segments.length - 1].end_s : 0;

  const jumpTo = (seconds: number) => {
    if (audioRef.current) {
      audioRef.current.currentTime = seconds;
      audioRef.current.play().catch(() => undefined);
    }
  };

  return (
    <article className="reader panel">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="row">
          <span className="tag">{n.note_type}</span>
          <span className="muted mono">{formatDate(n.updated_at)}</span>
        </div>
        <button className="btn" onClick={() => (tts.playing ? tts.stop() : tts.play(n.body || n.title))}>
          {tts.playing ? "停止朗读" : "朗读"}
        </button>
      </div>
      <h2 className="detail-title">{n.title}</h2>
      <p className="muted mono">{n.rel_path}</p>

      {n.note_type === "voice" && transcript.data?.has_audio && (
        <div className="audio-bar">
          <audio
            ref={audioRef}
            src={audioUrl(noteId)}
            controls
            onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
          />
          <span className="mono muted">{formatClock(currentTime)} / {formatClock(duration)}</span>
        </div>
      )}

      <div className="detail-block">
        <h3>正文</h3>
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{n.body || "（空）"}</ReactMarkdown>
      </div>

      {n.links.length > 0 && (
        <div className="detail-block">
          <h3>双链</h3>
          <div className="row">{n.links.map((l) => <span key={l} className="tag">{l}</span>)}</div>
        </div>
      )}

      {segments.length > 0 && (
        <div className="detail-block">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3 style={{ margin: 0 }}>原始转写（点击片段跳转播放）</h3>
            {editing ? (
              <div className="row">
                <button className="btn" onClick={() => setEditing(false)}>取消</button>
                <button
                  className="btn btn-primary"
                  disabled={saveTranscript.isPending}
                  onClick={() => saveTranscript.mutate(drafts)}
                >
                  保存
                </button>
              </div>
            ) : (
              <button
                className="btn"
                onClick={() => {
                  setDrafts(segments.map((seg) => seg.text));
                  setEditing(true);
                }}
              >
                编辑文本
              </button>
            )}
          </div>
          {editing ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
              {segments.map((seg, i) => (
                <div key={seg.idx} className="seg" style={{ cursor: "default" }}>
                  <time onClick={() => jumpTo(seg.start_s)} style={{ cursor: "pointer" }}>{formatClock(seg.start_s)}</time>
                  <input
                    className="mini-search"
                    value={drafts[i] ?? ""}
                    onChange={(e) => {
                      const next = [...drafts];
                      next[i] = e.target.value;
                      setDrafts(next);
                    }}
                  />
                </div>
              ))}
              {saveTranscript.error && <p className="muted">保存失败：{String(saveTranscript.error)}</p>}
            </div>
          ) : (
            segments.map((seg, i) => (
              <div
                key={seg.idx}
                className={"seg" + (i === activeIdx ? " is-active" : "")}
                onClick={() => jumpTo(seg.start_s)}
              >
                <time>{formatClock(seg.start_s)}</time>
                <p>{seg.text}</p>
              </div>
            ))
          )}
        </div>
      )}

      <ReviewBlock noteId={noteId} />

      {n.tags.length > 0 && (
        <div className="detail-block">
          <h3>标签</h3>
          <div className="row">{n.tags.map((t) => <span key={t} className="tag">{t}</span>)}</div>
        </div>
      )}
    </article>
  );
}

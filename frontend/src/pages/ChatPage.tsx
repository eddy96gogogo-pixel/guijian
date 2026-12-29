import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  createConversation, fetchConversations, fetchMessages, fetchRealtimeSettings, fetchRuntimeStatus,
  streamChat, transcribeAudio, type ChatMessage,
} from "../api";
import { StreamingAsrClient } from "../lib/streamingAsr";
import { useTtsPlayer } from "../lib/tts";
import { TtsQueue } from "../lib/ttsQueue";
import { useVad } from "../lib/vad";
import { WebRtcVoiceSession } from "../lib/webrtcVoice";

type VoiceState = "listening" | "hearing" | "transcribing" | "thinking" | "speaking";

const VOICE_LABEL: Record<VoiceState, string> = {
  listening: "聆听中…",
  hearing: "正在听…",
  transcribing: "识别中…",
  thinking: "思考中…",
  speaking: "回答中…",
};

export default function ChatPage() {
  const qc = useQueryClient();
  const conversations = useQuery({ queryKey: ["conversations"], queryFn: fetchConversations });
  const runtime = useQuery({ queryKey: ["runtime-status"], queryFn: fetchRuntimeStatus });
  const [activeId, setActiveId] = useState<number | null>(null);
  const [mode, setMode] = useState<"notes" | "free">("notes");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [voiceErr, setVoiceErr] = useState<string | null>(null);
  const [micLevel, setMicLevel] = useState(0);
  const lastLevelAtRef = useRef(0);
  const [voiceActive, setVoiceActive] = useState(false);
  const [voiceState, setVoiceState] = useState<VoiceState | null>(null);
  const [voiceTransport, setVoiceTransport] = useState<"ws" | "webrtc">("ws");
  const [partialText, setPartialText] = useState("");
  const abortRef = useRef<(() => void) | null>(null);
  const streamTextRef = useRef("");
  const streamingRef = useRef(false);
  const voiceActiveRef = useRef(false);
  const voiceStateRef = useRef<VoiceState | null>(null);
  const activeIdRef = useRef<number | null>(null);
  const ttsQueueRef = useRef<TtsQueue | null>(null);
  const asrClientRef = useRef<StreamingAsrClient | null>(null);
  const webrtcRef = useRef<WebRtcVoiceSession | null>(null);
  const tts = useTtsPlayer();
  const vad = useVad();

  const voiceReady = Boolean(runtime.data?.asr_ready && runtime.data?.tts_ready);

  useEffect(() => { activeIdRef.current = activeId; }, [activeId]);
  useEffect(() => { voiceStateRef.current = voiceState; }, [voiceState]);
  useEffect(() => { voiceActiveRef.current = voiceActive; }, [voiceActive]);

  const sendText = useCallback(
    (raw: string) => {
      const text = raw.trim();
      if (!text || activeId === null || streaming) return;
      setInput("");
      setStreaming(true);
      streamingRef.current = true;
      streamTextRef.current = "";
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), role: "user", content: text, citations: [] },
        { id: Date.now() + 1, role: "assistant", content: "", citations: [] },
      ]);
      abortRef.current = streamChat(
        activeId, text, mode,
        (delta) => {
          streamTextRef.current += delta;
          setMessages((prev) => {
            const next = [...prev];
            const last = next[next.length - 1];
            next[next.length - 1] = { ...last, content: last.content + delta };
            return next;
          });
        },
        () => {
          streamingRef.current = false;
          setStreaming(false);
          qc.invalidateQueries({ queryKey: ["conversations"] });
          if (autoSpeak && streamTextRef.current.trim()) tts.play(streamTextRef.current);
        }
      );
    },
    [activeId, mode, streaming, autoSpeak, qc, tts]
  );

  // ---------- 全双工实时语音对话 ----------
  const flushTts = useCallback((force: boolean): number => {
    const queue = ttsQueueRef.current;
    if (!queue) return 0;
    let count = 0;
    let buf = ttsTextRef.current;
    const boundary = /[。！？!?\n]/;
    for (;;) {
      const m = boundary.exec(buf);
      if (!m) break;
      const idx = m.index;
      const chunk = buf.slice(0, idx + 1).trim();
      buf = buf.slice(idx + 1);
      ttsTextRef.current = buf;
      if (chunk) {
        void queue.enqueue(chunk);
        count += 1;
        setVoiceState("speaking");
      }
    }
    if (buf.length > 60 || (force && buf.trim())) {
      const chunk = buf.trim();
      ttsTextRef.current = "";
      if (chunk) {
        void queue.enqueue(chunk);
        count += 1;
        setVoiceState("speaking");
      }
    }
    return count;
  }, []);

  const ttsTextRef = useRef("");

  const handleBargeIn = useCallback(() => {
    if (!voiceActiveRef.current) return;
    const playing = ttsQueueRef.current?.playing ?? false;
    if (playing || streamingRef.current) {
      abortRef.current?.();
      ttsQueueRef.current?.stop();
      ttsTextRef.current = "";
      streamingRef.current = false;
      setStreaming(false);
      setVoiceState("listening");
    }
  }, []);

  const sendVoiceText = useCallback(
    (text: string) => {
      const convId = activeIdRef.current;
      if (convId === null) return;
      setStreaming(true);
      streamingRef.current = true;
      setVoiceState("thinking");
      ttsTextRef.current = "";
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), role: "user", content: text, citations: [] },
        { id: Date.now() + 1, role: "assistant", content: "", citations: [] },
      ]);
      abortRef.current = streamChat(
        convId, text, mode,
        (delta) => {
          setMessages((prev) => {
            const next = [...prev];
            const last = next[next.length - 1];
            next[next.length - 1] = { ...last, content: last.content + delta };
            return next;
          });
          ttsTextRef.current += delta;
          flushTts(false);
        },
        () => {
          const chunks = flushTts(true);
          streamingRef.current = false;
          setStreaming(false);
          // 有朗读分片时保持「回答中…」直到 TTS 播完（由轮询 effect 切回聆听）；无内容则直接回到聆听
          if (chunks === 0) setVoiceState("listening");
          qc.invalidateQueries({ queryKey: ["conversations"] });
        }
      );
    },
    [mode, flushTts, qc]
  );

  const handleUtterance = useCallback(
    async (wav: Blob) => {
      if (!voiceActiveRef.current) return;
      const st = voiceStateRef.current;
      if (st === "transcribing" || st === "thinking") return;
      setVoiceState("transcribing");
      setPartialText("");
      try {
        const res = await transcribeAudio(new File([wav], "utterance.wav", { type: "audio/wav" }));
        const text = (res.text || "").trim();
        if (!text) {
          setVoiceState("listening");
          return;
        }
        sendVoiceText(text);
      } catch (e) {
        setVoiceErr("语音识别失败：" + String(e));
        setVoiceState("listening");
      }
    },
    [sendVoiceText]
  );

  const startVoiceMode = useCallback(async () => {
    setVoiceErr(null);
    if (activeIdRef.current === null) {
      const c = await createConversation();
      await qc.invalidateQueries({ queryKey: ["conversations"] });
      setActiveId(c.id);
      activeIdRef.current = c.id;
    }
    ttsQueueRef.current = ttsQueueRef.current ?? new TtsQueue();
    setVoiceActive(true);
    voiceActiveRef.current = true;
    setVoiceState("listening");
    setPartialText("");

    // 传输选择：WebRTC（方案 B）或 WebSocket（方案 A），来自「模型与设置 → 实时语音」
    const rt = await fetchRealtimeSettings().catch(() => null);
    const useWebrtc = rt?.transport === "webrtc" && rt.webrtc_available !== false;
    setVoiceTransport(useWebrtc ? "webrtc" : "ws");
    if (useWebrtc) {
      const session = new WebRtcVoiceSession({
        onSpeechStart: () => {
          setPartialText("");
          setVoiceState("hearing");
        },
        onSpeechBargeIn: () => {
          handleBargeIn();
        },
        onPartial: (text) => setPartialText(text),
        onFinal: (text) => {
          setPartialText("");
          if (!voiceActiveRef.current) return;
          const finalText = (text || "").trim();
          if (finalText) sendVoiceText(finalText);
          else setVoiceState("listening");
        },
        onError: (msg) => setVoiceErr(msg),
      });
      webrtcRef.current = session;
      try {
        await session.start();
      } catch (e) {
        setVoiceErr("WebRTC 语音启动失败：" + String(e));
      }
      return;
    }

    // 流式 ASR（WebSocket 路径）：说话时实时把 PCM 发给后端，边识别边显示 partial
    const asrClient = new StreamingAsrClient({
      onPartial: (text) => setPartialText(text),
      onFinal: (text) => {
        setPartialText("");
        if (!voiceActiveRef.current) return;
        const finalText = (text || "").trim();
        if (finalText) {
          sendVoiceText(finalText);
        } else {
          setVoiceState("listening");
        }
      },
      onError: (msg) => setVoiceErr(msg),
    });
    asrClient.connect();
    asrClientRef.current = asrClient;

    vad.start({
      onSpeechStart: () => {
        setPartialText("");
        setVoiceState("hearing");
        asrClientRef.current?.utteranceStart();
      },
      onSpeechBargeIn: () => {
        handleBargeIn();
      },
      onAudioFrame: (frame) => {
        if (voiceStateRef.current !== "thinking") {
          asrClientRef.current?.sendPcm(frame);
        }
      },
      onUtterance: (wav) => {
        const client = asrClientRef.current;
        if (client && client.isOpen) {
          const st = voiceStateRef.current;
          if (st === "transcribing" || st === "thinking") return;
          setVoiceState("transcribing");
          client.utteranceEnd();
        } else {
          void handleUtterance(wav);
        }
      },
      onSpeechCancel: () => {
        setPartialText("");
        setVoiceState("listening");
        asrClientRef.current?.utteranceStart();
      },
      onLevel: (rms) => {
        const now = performance.now();
        if (now - lastLevelAtRef.current > 80) {
          lastLevelAtRef.current = now;
          setMicLevel(Math.min(1, rms * 25));
        }
      },
      onError: (e) => setVoiceErr("麦克风不可用：" + String(e)),
    });
  }, [qc, vad, handleBargeIn, handleUtterance, sendVoiceText]);

  const stopVoiceMode = useCallback(() => {
    vad.stop();
    asrClientRef.current?.close();
    asrClientRef.current = null;
    webrtcRef.current?.stop();
    webrtcRef.current = null;
    ttsQueueRef.current?.stop();
    abortRef.current?.();
    streamingRef.current = false;
    setStreaming(false);
    setVoiceActive(false);
    voiceActiveRef.current = false;
    setVoiceState(null);
    setMicLevel(0);
    setPartialText("");
  }, [vad]);

  // 播放完成后自动回到「聆听」
  useEffect(() => {
    if (!voiceActive) return;
    const timer = window.setInterval(() => {
      if (
        voiceStateRef.current === "speaking" &&
        !streamingRef.current &&
        !(ttsQueueRef.current?.playing ?? false)
      ) {
        setVoiceState("listening");
      }
    }, 250);
    return () => window.clearInterval(timer);
  }, [voiceActive]);

  useEffect(() => () => {
    vad.stop();
    asrClientRef.current?.close();
    webrtcRef.current?.stop();
    ttsQueueRef.current?.stop();
    abortRef.current?.();
  }, [vad]);

  // ---------- 会话切换 ----------
  useEffect(() => {
    if (activeId === null && (conversations.data ?? []).length > 0) setActiveId(conversations.data![0].id);
  }, [conversations.data, activeId]);

  useEffect(() => {
    if (activeId === null) { setMessages([]); return; }
    fetchMessages(activeId).then(setMessages).catch(() => setMessages([]));
  }, [activeId]);

  const newConversation = async () => {
    const c = await createConversation();
    await qc.invalidateQueries({ queryKey: ["conversations"] });
    setActiveId(c.id);
  };

  const send = () => sendText(input);

  return (
    <div className="page">
      <header className="topbar"><h1>对话</h1></header>
      <section className="content">
        <div className="notes-layout">
          <aside className="panel">
            <div className="panel-head">
              <h2>会话</h2>
              <button className="btn" onClick={newConversation}>新对话</button>
            </div>
            <ul className="list">
              {(conversations.data ?? []).map((c) => (
                <li key={c.id}>
                  <button
                    className={"index-row" + (c.id === activeId ? " is-active" : "")}
                    onClick={() => setActiveId(c.id)}
                  >
                    <span className="index-title">{c.title}</span>
                  </button>
                </li>
              ))}
              {(conversations.data ?? []).length === 0 && <li className="muted">还没有会话。</li>}
            </ul>
          </aside>
          <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 480 }}>
            <div className="panel-head">
              <div className="row">
                <button className={"tab" + (mode === "notes" ? " is-active" : "")} onClick={() => setMode("notes")}>结合笔记</button>
                <button className={"tab" + (mode === "free" ? " is-active" : "")} onClick={() => setMode("free")}>自由讨论</button>
              </div>
              <div className="row">
                <label className="row" style={{ gap: 4 }} title="文字对话时，回答完成后自动朗读">
                  <input type="checkbox" checked={autoSpeak} onChange={(e) => setAutoSpeak(e.target.checked)} />
                  朗读回复
                </label>
                <button
                  className={"btn" + (voiceActive ? " btn-primary" : "")}
                  disabled={!voiceReady || activeId === null}
                  title={voiceReady ? "语音通话：持续聆听，直接开口即可打断回答（建议戴耳机）" : "需要先配置 ASR 与 TTS"}
                  onClick={() => (voiceActive ? stopVoiceMode() : void startVoiceMode())}
                >
                  {voiceActive ? `通话中 · ${voiceState ? VOICE_LABEL[voiceState] : ""}` : "📞 语音通话"}
                </button>
              </div>
            </div>
            <div className="ask-thread" style={{ padding: 14, flex: 1 }}>
              {messages.map((m) => (
                <div key={m.id} className={m.role === "user" ? "bubble-user" : "agent-answer"}>
                  {m.content || (m.role === "assistant" && streaming ? "…" : "")}
                  {m.citations?.length > 0 && (
                    <div className="row" style={{ marginTop: 6 }}>
                      {m.citations.map((c, i) => (
                        <Link key={i} className="tag" to={`/notes/${c.note_id}`}>▸ 引用 #{c.note_id}</Link>
                      ))}
                    </div>
                  )}
                </div>
              ))}
              {partialText && <div className="partial-transcript">{partialText}</div>}
            </div>
            {voiceActive ? (
              <div className="voice-bar">
                <div className="row">
                  <span className={"voice-dot" + (voiceState === "speaking" ? " is-speaking" : "")} />
                  <strong>{voiceState ? VOICE_LABEL[voiceState] : "聆听中…"}</strong>
                  <span className="mic-level" title="麦克风音量"><i style={{ width: `${Math.round(micLevel * 100)}%` }} /></span>
                  <span className="muted">{voiceTransport === "webrtc" ? "WebRTC" : "WebSocket"} · 直接开口即可打断当前回答 · 建议戴耳机</span>
                </div>
                <button className="btn btn-primary" onClick={stopVoiceMode}>结束通话</button>
              </div>
            ) : (
              <div className="ask-form" style={{ padding: 12, borderTop: "1px solid var(--line)" }}>
                <input
                  placeholder={activeId === null ? "先点「新对话」" : "讨论技术，或问你的笔记…"}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") send(); }}
                  disabled={activeId === null}
                />
                <button className="btn btn-primary" onClick={send} disabled={streaming || activeId === null}>发送</button>
              </div>
            )}
            {voiceErr && <p className="muted" style={{ padding: "0 12px 8px", margin: 0 }}>{voiceErr}</p>}
          </div>
        </div>
      </section>
    </div>
  );
}

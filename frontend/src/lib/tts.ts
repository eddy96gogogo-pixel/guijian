import { useCallback, useEffect, useRef, useState } from "react";

const SAMPLE_RATE = 24000;

export interface TtsHandle {
  stop: () => void;
}

export function playTtsStream(text: string, onState: (playing: boolean) => void): TtsHandle {
  const controller = new AbortController();
  const AudioCtor: typeof AudioContext =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const audioCtx = new AudioCtor();
  let nextTime = 0;
  let finished = false;
  const sources: AudioBufferSourceNode[] = [];

  const closeLater = () => {
    const remainMs = Math.max(0, (nextTime - audioCtx.currentTime) * 1000);
    window.setTimeout(() => {
      try { audioCtx.close(); } catch { /* ignore */ }
    }, remainMs + 300);
  };

  const finish = () => {
    if (finished) return;
    finished = true;
    onState(false);
    closeLater();
  };

  onState(true);

  fetch("/api/tts/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal: controller.signal,
  })
    .then(async (res) => {
      if (!res.ok || !res.body) { finish(); return; }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() ?? "";
        for (const part of parts) {
          const line = part.split("\n").find((l) => l.startsWith("data:"));
          if (!line) continue;
          const payload = line.slice(5).trim();
          if (payload === "[DONE]") continue;
          let data: { pcm?: string };
          try { data = JSON.parse(payload); } catch { continue; }
          if (!data.pcm) continue;
          const bin = atob(data.pcm);
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          const view = new DataView(bytes.buffer);
          const samples = Math.floor(bytes.length / 2);
          if (samples === 0) continue;
          const audioBuf = audioCtx.createBuffer(1, samples, SAMPLE_RATE);
          const chan = audioBuf.getChannelData(0);
          for (let i = 0; i < samples; i++) chan[i] = view.getInt16(i * 2, true) / 32768;
          const src = audioCtx.createBufferSource();
          src.buffer = audioBuf;
          src.connect(audioCtx.destination);
          const now = audioCtx.currentTime;
          if (nextTime < now) nextTime = now + 0.02;
          src.start(nextTime);
          nextTime += audioBuf.duration;
          sources.push(src);
        }
      }
      finish();
    })
    .catch(() => finish());

  return {
    stop: () => {
      if (finished) return;
      finished = true;
      controller.abort();
      for (const s of sources) {
        try { s.stop(); } catch { /* ignore */ }
      }
      try { audioCtx.close(); } catch { /* ignore */ }
      onState(false);
    },
  };
}

export function useTtsPlayer() {
  const handleRef = useRef<TtsHandle | null>(null);
  const [playing, setPlaying] = useState(false);

  const stop = useCallback(() => {
    handleRef.current?.stop();
    handleRef.current = null;
    setPlaying(false);
  }, []);

  const play = useCallback((text: string) => {
    handleRef.current?.stop();
    handleRef.current = null;
    if (!text.trim()) return;
    setPlaying(true);
    handleRef.current = playTtsStream(text, (p) => {
      if (!p) {
        setPlaying(false);
        handleRef.current = null;
      }
    });
  }, []);

  useEffect(() => () => { handleRef.current?.stop(); }, []);

  return { playing, play, stop };
}

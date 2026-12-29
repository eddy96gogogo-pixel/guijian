const SAMPLE_RATE = 24000;

export class TtsQueue {
  private ctx: AudioContext | null = null;
  private nextTime = 0;
  private endedAt = 0;
  private sources: AudioBufferSourceNode[] = [];
  private controllers = new Set<AbortController>();
  private pending = 0;

  private ensureCtx(): AudioContext {
    if (!this.ctx) {
      const Ctor: typeof AudioContext =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = new Ctor();
      this.nextTime = 0;
      this.endedAt = 0;
    }
    return this.ctx;
  }

  get playing(): boolean {
    return this.ctx !== null && (this.ctx.currentTime < this.endedAt || this.pending > 0);
  }

  async enqueue(text: string): Promise<void> {
    const t = text.trim();
    if (!t) return;
    const ctx = this.ensureCtx();
    const ctrl = new AbortController();
    this.controllers.add(ctrl);
    this.pending += 1;
    try {
      const res = await fetch("/api/tts/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: t }),
        signal: ctrl.signal,
      });
      if (!res.ok || !res.body) return;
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
          const audioBuf = ctx.createBuffer(1, samples, SAMPLE_RATE);
          const chan = audioBuf.getChannelData(0);
          for (let i = 0; i < samples; i++) chan[i] = view.getInt16(i * 2, true) / 32768;
          const src = ctx.createBufferSource();
          src.buffer = audioBuf;
          src.connect(ctx.destination);
          const now = ctx.currentTime;
          if (this.nextTime < now) this.nextTime = now + 0.02;
          src.start(this.nextTime);
          this.nextTime += audioBuf.duration;
          this.endedAt = this.nextTime;
          this.sources.push(src);
        }
      }
    } catch {
      /* aborted or network error */
    } finally {
      this.controllers.delete(ctrl);
      this.pending = Math.max(0, this.pending - 1);
    }
  }

  stop(): void {
    for (const c of this.controllers) {
      try { c.abort(); } catch { /* ignore */ }
    }
    this.controllers.clear();
    for (const s of this.sources) {
      try { s.stop(); } catch { /* ignore */ }
    }
    this.sources = [];
    if (this.ctx) {
      try { this.ctx.close().catch(() => undefined); } catch { /* ignore */ }
      this.ctx = null;
    }
    this.nextTime = 0;
    this.endedAt = 0;
    this.pending = 0;
  }
}

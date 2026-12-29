const SAMPLE_RATE = 24000;

/**
 * 流式 TTS 播放队列。
 *
 * 关键点：多个句子会先后调用 enqueue，但每次 enqueue 都会各自发起一个
 * /api/tts/stream（SSE）。如果并发进行，多个句子的音频分片会交错排进
 * 同一个 AudioContext，听起来就是句子串音/乱序。因此这里用一条 promise
 * 链串行处理：上一句的流全部收完并排好，才开始下一句的流式合成。
 */
export class TtsQueue {
  private ctx: AudioContext | null = null;
  private nextTime = 0;
  private endedAt = 0;
  private sources: AudioBufferSourceNode[] = [];
  private controllers = new Set<AbortController>();
  private pending = 0;
  private chain: Promise<void> = Promise.resolve();
  private gen = 0;

  private ensureCtx(): AudioContext {
    if (!this.ctx) {
      const Ctor: typeof AudioContext =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = new Ctor();
      this.nextTime = 0;
      this.endedAt = 0;
    }
    if (this.ctx.state === "suspended") {
      void this.ctx.resume().catch(() => undefined);
    }
    return this.ctx;
  }

  get playing(): boolean {
    return this.ctx !== null && (this.ctx.currentTime < this.endedAt || this.pending > 0);
  }

  enqueue(text: string): Promise<void> {
    const t = text.trim();
    if (!t) return Promise.resolve();
    const myGen = this.gen;
    this.pending += 1;
    const task = this.chain
      .then(() => this.process(t, myGen))
      .finally(() => {
        this.pending = Math.max(0, this.pending - 1);
      });
    this.chain = task.catch(() => undefined);
    return task;
  }

  private async process(text: string, myGen: number): Promise<void> {
    if (myGen !== this.gen) return;
    const ctx = this.ensureCtx();
    const ctrl = new AbortController();
    this.controllers.add(ctrl);
    try {
      const res = await fetch("/api/tts/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
        signal: ctrl.signal,
      });
      if (!res.ok || !res.body) return;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (myGen !== this.gen) return;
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
    }
  }

  stop(): void {
    this.gen += 1;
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
    this.chain = Promise.resolve();
  }
}

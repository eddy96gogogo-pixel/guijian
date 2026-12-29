export interface StreamingAsrHandlers {
  onPartial?: (text: string) => void;
  onFinal?: (text: string) => void;
  onError?: (message: string) => void;
  onOpen?: () => void;
}

type Pending = string | ArrayBuffer;

function samplesToInt16(samples: Float32Array): Int16Array {
  const buf = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    buf[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return buf;
}

/**
 * 流式 ASR 客户端（WebSocket /api/asr/stream）：
 * - 说话期间把 16k PCM 帧实时发给后端，后端周期性回 partial
 * - 说完发 utterance_end，后端回 final
 * - 连接未就绪时把消息排队，连上后按顺序发出
 */
export class StreamingAsrClient {
  private ws: WebSocket | null = null;
  private pending: Pending[] = [];
  private closed = false;
  private handlers: StreamingAsrHandlers;

  constructor(handlers: StreamingAsrHandlers) {
    this.handlers = handlers;
  }

  connect(): void {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/api/asr/stream`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      this.handlers.onOpen?.();
      const pending = this.pending;
      this.pending = [];
      for (const item of pending) {
        try { ws.send(item); } catch { /* ignore */ }
      }
    };
    ws.onmessage = (event) => {
      if (typeof event.data !== "string") return;
      let data: { type?: string; text?: string; message?: string };
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      if (data.type === "partial" && data.text) {
        this.handlers.onPartial?.(data.text);
      } else if (data.type === "final") {
        this.handlers.onFinal?.(data.text ?? "");
      } else if (data.type === "error") {
        this.handlers.onError?.(data.message ?? "asr stream error");
      }
    };
    ws.onerror = () => {
      this.handlers.onError?.("语音识别连接失败");
    };
    ws.onclose = () => {
      if (!this.closed) {
        this.handlers.onError?.("语音识别连接已断开");
      }
    };
  }

  get isOpen(): boolean {
    return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
  }

  private send(payload: Pending): void {
    if (this.closed) return;
    const ws = this.ws;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(payload);
    } else if (this.pending.length < 2000) {
      this.pending.push(payload);
    }
  }

  utteranceStart(): void {
    this.send(JSON.stringify({ type: "utterance_start" }));
  }

  sendPcm(samples: Float32Array): void {
    if (this.closed || samples.length === 0) return;
    const pcm = samplesToInt16(samples);
    this.send(pcm.buffer as ArrayBuffer);
  }

  utteranceEnd(): void {
    this.send(JSON.stringify({ type: "utterance_end" }));
  }

  close(): void {
    this.closed = true;
    this.pending = [];
    try { this.ws?.close(); } catch { /* ignore */ }
    this.ws = null;
  }
}

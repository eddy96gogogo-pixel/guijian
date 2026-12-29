export interface WebRtcVoiceHandlers {
  onPartial: (text: string) => void;
  onFinal: (text: string) => void;
  onSpeechStart?: () => void;
  onSpeechBargeIn?: () => void;
  onError?: (message: string) => void;
  onAnswer?: () => void;
}

interface SignalMsg {
  type?: string;
  sdp?: string;
  text?: string;
  message?: string;
}

/**
 * WebRTC 语音会话（方案 B）：
 * - 音频走 WebRTC（Opus/SRTP/UDP，浏览器原生 AEC/降噪）
 * - 信令 + 识别事件走 WebSocket /api/realtime/webrtc
 * - 服务端做 VAD 与流式 ASR，返回 vad.speech_start / asr.partial / asr.final
 */
export class WebRtcVoiceSession {
  private pc: RTCPeerConnection | null = null;
  private ws: WebSocket | null = null;
  private stream: MediaStream | null = null;
  private closed = false;
  private handlers: WebRtcVoiceHandlers;

  constructor(handlers: WebRtcVoiceHandlers) {
    this.handlers = handlers;
  }

  async start(): Promise<void> {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (this.closed) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    this.stream = stream;
    const pc = new RTCPeerConnection();
    this.pc = pc;
    stream.getTracks().forEach((track) => pc.addTrack(track, stream));
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") {
        this.handlers.onError?.("WebRTC 连接失败");
      }
    };
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/api/realtime/webrtc`);
    this.ws = ws;
    ws.onopen = async () => {
      try {
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        if (pc.iceGatheringState !== "complete") {
          await new Promise<void>((resolve) => {
            const timer = window.setTimeout(resolve, 1500);
            const check = () => {
              if (pc.iceGatheringState === "complete") {
                window.clearTimeout(timer);
                resolve();
              }
            };
            pc.addEventListener("icegatheringstatechange", check);
          });
        }
        if (this.closed) return;
        ws.send(JSON.stringify({ type: "offer", sdp: pc.localDescription?.sdp ?? offer.sdp }));
      } catch (err) {
        this.handlers.onError?.("WebRTC 协商失败：" + String(err));
      }
    };
    ws.onmessage = async (ev) => {
      if (typeof ev.data !== "string") return;
      let msg: SignalMsg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (msg.type === "answer") {
        try {
          await pc.setRemoteDescription({ type: "answer", sdp: msg.sdp ?? "" });
          this.handlers.onAnswer?.();
        } catch (err) {
          this.handlers.onError?.("WebRTC 应答失败：" + String(err));
        }
      } else if (msg.type === "vad.speech_start") {
        this.handlers.onSpeechStart?.();
      } else if (msg.type === "vad.barge_in") {
        this.handlers.onSpeechBargeIn?.();
      } else if (msg.type === "asr.partial") {
        this.handlers.onPartial(msg.text ?? "");
      } else if (msg.type === "asr.final") {
        this.handlers.onFinal(msg.text ?? "");
      } else if (msg.type === "error") {
        this.handlers.onError?.(msg.message ?? "WebRTC 语音错误");
      }
    };
    ws.onerror = () => {
      if (!this.closed) this.handlers.onError?.("WebRTC 信令连接失败");
    };
    ws.onclose = () => {
      if (!this.closed) this.handlers.onError?.("WebRTC 信令连接断开");
    };
  }

  stop(): void {
    this.closed = true;
    try { this.ws?.close(); } catch { /* ignore */ }
    this.ws = null;
    try { this.pc?.close(); } catch { /* ignore */ }
    this.pc = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
  }
}

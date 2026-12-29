import { useCallback, useMemo, useRef } from "react";

const TARGET_RATE = 16000;
const MIN_SPEECH_THRESHOLD = 0.008;
const NOISE_FACTOR = 3;
const SILENCE_MS = 700;
const MIN_SPEECH_MS = 250;
const MAX_UTTERANCE_MS = 20000;
/** 近场判定：打断时的语音电平需达到本人历史语音电平的这个比例（远处说话通常只有 10%~30%） */
const NEAR_FIELD_FACTOR = 0.4;

export interface VadHandlers {
  onSpeechStart?: () => void;
  /** 本次说话被判定为“近场人声”（电平达到本人历史语音电平的 NEAR_FIELD_FACTOR 以上）——用于打断判断 */
  onSpeechBargeIn?: () => void;
  /** 说话期间的 16k 单声道 float 帧（供流式 ASR 使用） */
  onAudioFrame?: (samples: Float32Array) => void;
  /** 说话结束（静音超时或达到最长时长），附带整段 WAV（用于非流式兜底） */
  onUtterance: (wav: Blob) => void;
  /** 太短被丢弃（reset） */
  onSpeechCancel?: () => void;
  onLevel?: (rms: number) => void;
  onError?: (err: unknown) => void;
}

export interface VadSession {
  stop: () => void;
}

function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (off: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let off = 44;
  for (let i = 0; i < samples.length; i++, off += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([view], { type: "audio/wav" });
}

export function startVad(handlers: VadHandlers): VadSession {
  let stopped = false;
  let audioCtx: AudioContext | null = null;
  let stream: MediaStream | null = null;
  let proc: ScriptProcessorNode | null = null;
  let mute: GainNode | null = null;
  let speech = false;
  let speechStartedAt = 0;
  let lastVoiceAt = 0;
  let chunks: Float32Array[] = [];
  let noiseFloor = 0.005;
  // —— 近场相对音量（方案 1）——
  let userLevel = 0;        // 本人历史语音电平（EMA，0 表示尚未学到）
  let speechRmsSum = 0;     // 当前这句话的有声帧 RMS 求和
  let speechFrames = 0;
  let bargeFired = false;   // 本轮说话是否已经触发过 onSpeechBargeIn

  const reset = () => {
    speech = false;
    chunks = [];
    speechStartedAt = 0;
    lastVoiceAt = 0;
    speechRmsSum = 0;
    speechFrames = 0;
    bargeFired = false;
  };

  const emit = () => {
    if (speechFrames > 0) {
      const avg = speechRmsSum / speechFrames;
      userLevel = userLevel === 0 ? avg : userLevel * 0.8 + avg * 0.2;
    }
    const total = chunks.reduce((n, c) => n + c.length, 0);
    if (total > 0) {
      const merged = new Float32Array(total);
      let off = 0;
      for (const c of chunks) {
        merged.set(c, off);
        off += c.length;
      }
      handlers.onUtterance(encodeWav(merged, TARGET_RATE));
    }
    reset();
  };

  const begin = async () => {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (stopped) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      audioCtx = new AudioContext();
      if (audioCtx.state === "suspended") {
        try { await audioCtx.resume(); } catch { /* ignore */ }
      }
      const src = audioCtx.createMediaStreamSource(stream);
      proc = audioCtx.createScriptProcessor(2048, 1, 1);
      mute = audioCtx.createGain();
      mute.gain.value = 0;
      const ratio = audioCtx.sampleRate / TARGET_RATE;

      proc.onaudioprocess = (ev) => {
        if (stopped) return;
        const input = ev.inputBuffer.getChannelData(0);
        const outLen = Math.floor(input.length / ratio);
        const out = new Float32Array(outLen);
        for (let i = 0; i < outLen; i++) {
          const startIdx = Math.floor(i * ratio);
          let sum = 0;
          let cnt = 0;
          const end = Math.min(input.length, startIdx + Math.ceil(ratio));
          for (let j = startIdx; j < end; j++) {
            sum += input[j];
            cnt++;
          }
          out[i] = cnt ? sum / cnt : 0;
        }
        let rms = 0;
        for (let i = 0; i < out.length; i++) rms += out[i] * out[i];
        rms = Math.sqrt(rms / Math.max(1, out.length));
        handlers.onLevel?.(rms);

        const now = performance.now();
        const threshold = Math.max(MIN_SPEECH_THRESHOLD, noiseFloor * NOISE_FACTOR);
        const isSpeech = rms > threshold;
        if (!speech) {
          // 跟踪环境底噪（慢速 EMA），说话时不更新
          noiseFloor = noiseFloor * 0.97 + rms * 0.03;
        }
        if (isSpeech) {
          if (!speech) {
            speech = true;
            speechStartedAt = now;
            chunks = [];
            speechRmsSum = 0;
            speechFrames = 0;
            bargeFired = false;
            handlers.onSpeechStart?.();
          }
          lastVoiceAt = now;
          speechRmsSum += rms;
          speechFrames += 1;
          // 近场相对音量：说话电平达到本人历史语音电平的 NEAR_FIELD_FACTOR 以上才算“可打断”
          if (!bargeFired && userLevel > 0) {
            const avg = speechRmsSum / speechFrames;
            if (avg >= userLevel * NEAR_FIELD_FACTOR) {
              bargeFired = true;
              handlers.onSpeechBargeIn?.();
            }
          }
        }
        if (speech) {
          chunks.push(out);
          handlers.onAudioFrame?.(out);
          if (!isSpeech && now - lastVoiceAt > SILENCE_MS) {
            if (now - speechStartedAt >= MIN_SPEECH_MS) emit();
            else {
              reset();
              handlers.onSpeechCancel?.();
            }
          } else if (now - speechStartedAt > MAX_UTTERANCE_MS) {
            emit();
          }
        }
      };

      src.connect(proc);
      proc.connect(mute);
      mute.connect(audioCtx.destination);
    } catch (err) {
      handlers.onError?.(err);
    }
  };
  void begin();

  return {
    stop: () => {
      stopped = true;
      try { proc?.disconnect(); } catch { /* ignore */ }
      try { mute?.disconnect(); } catch { /* ignore */ }
      try { audioCtx?.close(); } catch { /* ignore */ }
      stream?.getTracks().forEach((t) => t.stop());
    },
  };
}

export function useVad() {
  const ref = useRef<VadSession | null>(null);
  const start = useCallback((handlers: VadHandlers) => {
    ref.current?.stop();
    ref.current = startVad(handlers);
  }, []);
  const stop = useCallback(() => {
    ref.current?.stop();
    ref.current = null;
  }, []);
  // 注意：必须返回稳定引用——ChatPage 用 [vad] 作为清理 effect 的依赖，
  // 若每次渲染都返回新对象，每次状态更新都会触发 cleanup 把 VAD/WS 停掉。
  return useMemo(() => ({ start, stop }), [start, stop]);
}

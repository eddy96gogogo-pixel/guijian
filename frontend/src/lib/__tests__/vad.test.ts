import { describe, expect, it, vi } from "vitest";
import { startVad } from "../vad";

class FakeProc {
  onaudioprocess: ((ev: unknown) => void) | null = null;
  connect() {}
  disconnect() {}
}

let nowMs = 0;

function setupEnv() {
  nowMs = 0;
  const proc = new FakeProc();
  (globalThis as unknown as { performance: { now: () => number } }).performance = {
    now: () => nowMs,
  };
  Object.defineProperty(globalThis, "navigator", {
    value: {
      mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) },
    },
    configurable: true,
    writable: true,
  });
  class FakeCtx {
    state = "running";
    sampleRate = 48000;
    destination = {};
    createMediaStreamSource() {
      return { connect() {} };
    }
    createScriptProcessor() {
      return proc;
    }
    createGain() {
      return { gain: { value: 1 }, connect() {} };
    }
    resume() {
      return Promise.resolve();
    }
    close() {}
  }
  Object.defineProperty(globalThis, "AudioContext", {
    value: FakeCtx,
    configurable: true,
    writable: true,
  });
  return proc;
}

function feed(proc: FakeProc, frames: number, amp: number) {
  const input = new Float32Array(2048);
  for (let i = 0; i < 2048; i++) {
    input[i] = amp * Math.sin((2 * Math.PI * 440 * i) / 48000);
  }
  for (let f = 0; f < frames; f++) {
    nowMs += 42.7;
    proc.onaudioprocess?.({ inputBuffer: { getChannelData: () => input } });
  }
}

describe("vad near-field barge-in (方案 1)", () => {
  it("learns user level and blocks distant quiet speech; allows near-field speech", async () => {
    const proc = setupEnv();
    const onSpeechStart = vi.fn();
    const onSpeechBargeIn = vi.fn();
    const onUtterance = vi.fn();
    const session = startVad({ onSpeechStart, onSpeechBargeIn, onUtterance });
    await new Promise((r) => setTimeout(r, 0));

    // 1) 第一次说话（amp 0.2）→ 尚未学到本人电平，不触发 barge-in；说完后学到
    feed(proc, 12, 0.2);
    expect(onSpeechStart).toHaveBeenCalledTimes(1);
    expect(onSpeechBargeIn).toHaveBeenCalledTimes(0);
    feed(proc, 20, 0);
    expect(onUtterance).toHaveBeenCalledTimes(1);

    // 2) 远处小声（amp 0.04，约本人电平的 14%）持续说话 → 有 speechStart，但不触发打断
    feed(proc, 15, 0.04);
    expect(onSpeechStart).toHaveBeenCalledTimes(2);
    expect(onSpeechBargeIn).toHaveBeenCalledTimes(0);
    feed(proc, 20, 0);

    // 3) 本人正常音量（amp 0.18）→ 触发打断
    feed(proc, 8, 0.18);
    expect(onSpeechBargeIn).toHaveBeenCalledTimes(1);

    session.stop();
  });
});

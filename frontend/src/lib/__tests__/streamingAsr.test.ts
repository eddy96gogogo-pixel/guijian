import { describe, expect, it, vi } from "vitest";
import { StreamingAsrClient } from "../streamingAsr";

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  readyState = 0;
  sent: (string | ArrayBuffer)[] = [];
  binaryType = "";
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeWebSocket.last = this;
  }
  static last: FakeWebSocket | null = null;
  send(data: string | ArrayBuffer) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  message(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

describe("StreamingAsrClient", () => {
  it("queues messages before open, flushes in order, converts pcm to int16", () => {
    (globalThis as unknown as { window: unknown }).window = {
      location: { protocol: "http:", host: "localhost:5173" },
    };
    (globalThis as unknown as { WebSocket: unknown }).WebSocket = FakeWebSocket;

    const onPartial = vi.fn();
    const onFinal = vi.fn();
    const onError = vi.fn();
    const client = new StreamingAsrClient({ onPartial, onFinal, onError });
    client.connect();
    const ws = FakeWebSocket.last!;
    expect(ws.url).toBe("ws://localhost:5173/api/asr/stream");

    client.utteranceStart();
    client.sendPcm(new Float32Array([0, 0.5, -0.5]));
    expect(ws.sent.length).toBe(0);

    ws.open();
    expect(ws.sent.length).toBe(2);
    expect(ws.sent[0]).toBe(JSON.stringify({ type: "utterance_start" }));
    const pcm = new Int16Array(ws.sent[1] as ArrayBuffer);
    expect(pcm[0]).toBe(0);
    expect(pcm[1]).toBe(16383);
    expect(pcm[2]).toBe(-16384);

    ws.message({ type: "partial", text: "你好" });
    ws.message({ type: "final", text: "你好世界" });
    expect(onPartial).toHaveBeenCalledWith("你好");
    expect(onFinal).toHaveBeenCalledWith("你好世界");

    client.utteranceEnd();
    expect(ws.sent[2]).toBe(JSON.stringify({ type: "utterance_end" }));

    client.close();
    expect(ws.readyState).toBe(3);
  });
});

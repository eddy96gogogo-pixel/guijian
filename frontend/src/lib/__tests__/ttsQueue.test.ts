import { describe, expect, it, vi } from "vitest";
import { TtsQueue } from "../ttsQueue";

describe("TtsQueue", () => {
  it("schedules pcm chunks from SSE and can be stopped", async () => {
    const starts: number[] = [];
    let stopped = 0;
    class FakeCtx {
      currentTime = 0;
      destination = {};
      createBuffer(_c: number, length: number, _r: number) {
        return { duration: length / 24000, getChannelData: () => new Float32Array(length) };
      }
      createBufferSource() {
        return {
          buffer: null as unknown,
          connect() {},
          start(t: number) { starts.push(t); },
          stop() { stopped += 1; },
        };
      }
      close() { return Promise.resolve(); }
    }
    (globalThis as unknown as { window: unknown }).window = { AudioContext: FakeCtx };
    const enc = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(enc.encode('data: {"pcm":"AAAA"}\n\n'));
        controller.enqueue(enc.encode('data: {"pcm":"AAAA"}\n\n'));
        controller.enqueue(enc.encode("data: [DONE]\n\n"));
        controller.close();
      },
    });
    (globalThis as unknown as { fetch: unknown }).fetch = vi.fn(
      async () => new Response(body, { status: 200 })
    );

    const q = new TtsQueue();
    await q.enqueue("你好");
    expect(starts.length).toBe(2);
    expect(q.playing).toBe(true);

    q.stop();
    expect(stopped).toBeGreaterThanOrEqual(2);
    expect(q.playing).toBe(false);
  });
});

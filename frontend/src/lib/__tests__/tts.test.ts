import { describe, expect, it, vi } from "vitest";
import { playTtsStream } from "../tts";

describe("playTtsStream", () => {
  it("schedules every pcm chunk and finishes on DONE", async () => {
    const starts: number[] = [];
    class FakeCtx {
      currentTime = 0;
      destination = {};
      createBuffer(_channels: number, length: number, _rate: number) {
        return { duration: length / 24000, getChannelData: () => new Float32Array(length) };
      }
      createBufferSource() {
        return {
          buffer: null as unknown,
          connect() {},
          start(t: number) { starts.push(t); },
          stop() {},
        };
      }
      close() {}
    }
    (globalThis as unknown as { window: unknown }).window = {
      AudioContext: FakeCtx,
      setTimeout: globalThis.setTimeout,
    };

    const enc = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(enc.encode('data: {"pcm":"AAAA"}\n\n'));
        controller.enqueue(enc.encode('data: {"pcm":"AAAA"}\n\n'));
        controller.enqueue(enc.encode("data: [DONE]\n\n"));
        controller.close();
      },
    });
    (globalThis as unknown as { fetch: unknown }).fetch = vi.fn(async () => new Response(stream, { status: 200 }));

    const states: boolean[] = [];
    await new Promise<void>((resolve) => {
      playTtsStream("你好", (playing) => {
        states.push(playing);
        if (!playing) resolve();
      });
    });

    expect(starts.length).toBe(2);
    expect(states[0]).toBe(true);
    expect(states[states.length - 1]).toBe(false);
  });

  it("stop aborts the stream and reports not playing", async () => {
    class FakeCtx {
      currentTime = 0;
      destination = {};
      createBuffer() { return { duration: 0, getChannelData: () => new Float32Array(0) }; }
      createBufferSource() { return { buffer: null, connect() {}, start() {}, stop() {} }; }
      close() {}
    }
    (globalThis as unknown as { window: unknown }).window = {
      AudioContext: FakeCtx,
      setTimeout: globalThis.setTimeout,
    };
    (globalThis as unknown as { fetch: unknown }).fetch = vi.fn(
      async (_url: string, init?: { signal?: AbortSignal }) =>
        new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              init?.signal?.addEventListener("abort", () => controller.error(new Error("aborted")));
            },
          }),
          { status: 200 }
        )
    );

    const states: boolean[] = [];
    const handle = playTtsStream("你好", (playing) => states.push(playing));
    handle.stop();

    expect(states[0]).toBe(true);
    expect(states[states.length - 1]).toBe(false);
  });
});

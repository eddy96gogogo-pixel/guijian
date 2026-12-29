import { describe, expect, it } from "vitest";
import { activeSegmentIndex } from "../highlight";

const segments = [
  { idx: 0, start_s: 0, end_s: 4, text: "一" },
  { idx: 1, start_s: 4, end_s: 12.5, text: "二" },
];

describe("activeSegmentIndex", () => {
  it("finds the segment for a playback time", () => {
    expect(activeSegmentIndex(segments, 1.2)).toBe(0);
    expect(activeSegmentIndex(segments, 4)).toBe(1);
    expect(activeSegmentIndex(segments, 99)).toBe(-1);
  });
});

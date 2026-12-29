import type { TranscriptSegment } from "../api";

export function activeSegmentIndex(segments: TranscriptSegment[], currentTime: number): number {
  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    if (currentTime >= seg.start_s && currentTime < Math.max(seg.end_s, seg.start_s + 0.01)) {
      return i;
    }
  }
  return -1;
}

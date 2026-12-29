import { useCallback, useRef, useState } from "react";

export function useRecorder(onDone: (file: File) => void) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const recRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);

  const start = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (timerRef.current) window.clearInterval(timerRef.current);
        setRecording(false);
        const blob = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
        if (blob.size > 0) {
          const ext = rec.mimeType.includes("mp4") ? "m4a" : "webm";
          onDone(new File([blob], `录音-${Date.now()}.${ext}`, { type: blob.type }));
        }
      };
      rec.start();
      setRecording(true);
      setSeconds(0);
      timerRef.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
      recRef.current = rec;
    } catch (err) {
      window.alert("无法访问麦克风：" + String(err));
    }
  }, [onDone]);

  const stop = useCallback(() => {
    recRef.current?.stop();
  }, []);

  return { recording, seconds, start, stop };
}

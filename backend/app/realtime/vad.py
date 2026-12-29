from __future__ import annotations

import math
from array import array
from dataclasses import dataclass


@dataclass
class VadConfig:
    sample_rate: int = 16000
    frame_ms: int = 20
    min_speech_threshold: float = 0.008
    noise_factor: float = 3.0
    silence_ms: int = 700
    min_speech_ms: int = 250
    max_utterance_ms: int = 20000


class ServerVad:
    """服务端能量 VAD（WebRTC 音频路径用）。

    feed() 接收 16k 单声道 s16le PCM 字节，返回事件列表：
      ("speech_start", b"")          检测到说话开始
      ("utterance_end", pcm_bytes)   说完（静音超时或达到最长时长），payload 为整段 PCM
      ("cancel", b"")                太短被丢弃
    """

    def __init__(self, config: VadConfig | None = None):
        self.cfg = config or VadConfig()
        self._frame_bytes = int(self.cfg.sample_rate * self.cfg.frame_ms / 1000) * 2
        self._noise_floor = 0.005
        self._speech = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._utterance = bytearray()
        self._rem = bytearray()

    @property
    def speaking(self) -> bool:
        return self._speech

    def reset(self) -> None:
        self._speech = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._utterance.clear()
        self._rem.clear()

    def _rms(self, frame: bytes) -> float:
        samples = array("h")
        samples.frombytes(frame)
        if not samples:
            return 0.0
        total = 0.0
        for s in samples:
            v = s / 32768.0
            total += v * v
        return math.sqrt(total / len(samples))

    def feed(self, pcm: bytes) -> list[tuple[str, bytes]]:
        events: list[tuple[str, bytes]] = []
        buf = bytes(self._rem) + pcm
        n = len(buf) // self._frame_bytes
        if n == 0:
            self._rem = bytearray(buf)
            return events
        use = n * self._frame_bytes
        self._rem = bytearray(buf[use:])
        for i in range(n):
            frame = buf[i * self._frame_bytes:(i + 1) * self._frame_bytes]
            rms = self._rms(frame)
            threshold = max(self.cfg.min_speech_threshold, self._noise_floor * self.cfg.noise_factor)
            is_speech = rms > threshold
            if not self._speech:
                self._noise_floor = self._noise_floor * 0.97 + rms * 0.03
                if is_speech:
                    self._speech = True
                    self._speech_ms = 0
                    self._silence_ms = 0
                    self._utterance.clear()
                    events.append(("speech_start", b""))
            if self._speech:
                self._utterance.extend(frame)
                self._speech_ms += self.cfg.frame_ms
                if is_speech:
                    self._silence_ms = 0
                else:
                    self._silence_ms += self.cfg.frame_ms
                voiced_ms = self._speech_ms - self._silence_ms
                if self._silence_ms >= self.cfg.silence_ms:
                    if voiced_ms >= self.cfg.min_speech_ms:
                        events.append(("utterance_end", bytes(self._utterance)))
                    else:
                        events.append(("cancel", b""))
                    self._speech = False
                    self._speech_ms = 0
                    self._silence_ms = 0
                    self._utterance.clear()
                elif self._speech_ms >= self.cfg.max_utterance_ms:
                    events.append(("utterance_end", bytes(self._utterance)))
                    self._speech = False
                    self._speech_ms = 0
                    self._silence_ms = 0
                    self._utterance.clear()
        return events

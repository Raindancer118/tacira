"""Cuts a live 16 kHz mono stream into utterances using per-frame speech probabilities."""
from collections import deque
from dataclasses import dataclass
from typing import Callable

import numpy as np

SAMPLE_RATE = 16000
FRAME = 512  # Silero VAD frame, 32 ms


@dataclass
class SegmenterConfig:
    start_threshold: float = 0.5
    end_threshold: float = 0.35
    start_frames: int = 3           # ~96 ms of speech before an utterance opens
    end_silence_ms: int = 700
    pre_roll_ms: int = 300
    keep_tail_ms: int = 200
    partial_interval_ms: int = 500
    # long dictation without a real pause: from soft_max_s on, a breath is enough to close the utterance,
    # so text arrives sooner and the live preview stays short
    soft_max_s: float = 10.0
    breath_ms: int = 350
    max_utterance_s: float = 25.0


@dataclass
class Event:
    kind: str  # start | partial | final
    audio: np.ndarray | None = None


class Segmenter:
    def __init__(self, vad: Callable[[np.ndarray], float], config: SegmenterConfig | None = None):
        self.vad, self.cfg = vad, config or SegmenterConfig()
        ms = lambda v: max(1, round(v * SAMPLE_RATE / 1000 / FRAME))
        self._end_frames = ms(self.cfg.end_silence_ms)
        self._tail_frames = ms(self.cfg.keep_tail_ms)
        self._partial_frames = ms(self.cfg.partial_interval_ms)
        self._max_frames = int(self.cfg.max_utterance_s * SAMPLE_RATE / FRAME)
        self._soft_frames = int(self.cfg.soft_max_s * SAMPLE_RATE / FRAME)
        self._breath_frames = ms(self.cfg.breath_ms)
        self._pending = np.zeros(0, dtype=np.float32)
        self._pre = deque(maxlen=ms(self.cfg.pre_roll_ms) + self.cfg.start_frames)
        self._speech_run = 0
        self._utt: list[np.ndarray] | None = None
        self._silence = 0
        self._since_partial = 0

    @property
    def in_speech(self) -> bool:
        return self._utt is not None

    def feed(self, audio: np.ndarray) -> list[Event]:
        buf = np.concatenate([self._pending, audio.astype(np.float32, copy=False)])
        n = len(buf) // FRAME * FRAME
        self._pending = buf[n:]
        events: list[Event] = []
        for i in range(0, n, FRAME):
            events += self._frame(buf[i:i + FRAME])
        return events

    def flush(self) -> list[Event]:
        if self._utt is None:
            return []
        return [self._close(trim=False)]

    def _frame(self, frame: np.ndarray) -> list[Event]:
        p = self.vad(frame)
        if self._utt is None:
            self._pre.append(frame)
            self._speech_run = self._speech_run + 1 if p >= self.cfg.start_threshold else 0
            if self._speech_run < self.cfg.start_frames:
                return []
            self._utt, self._silence, self._since_partial = list(self._pre), 0, 0
            self._pre.clear()
            self._speech_run = 0
            return [Event("start")]

        self._utt.append(frame)
        self._silence = self._silence + 1 if p < self.cfg.end_threshold else 0
        if self._silence >= self._end_frames:
            return [self._close(trim=True)]
        if len(self._utt) >= self._soft_frames and self._silence >= self._breath_frames:
            return [self._close(trim=True)]
        if len(self._utt) >= self._max_frames:
            # forced cut mid-speech: start the next utterance right away so nothing is lost
            ev = self._close(trim=False)
            self._utt, self._silence, self._since_partial = [], 0, 0
            return [ev]
        self._since_partial += 1
        if self._since_partial >= self._partial_frames and self._silence == 0:
            self._since_partial = 0
            return [Event("partial", np.concatenate(self._utt))]
        return []

    def _close(self, trim: bool) -> Event:
        utt = self._utt
        if trim:
            utt = utt[:len(utt) - self._silence + self._tail_frames]
        self._utt, self._silence = None, 0
        return Event("final", np.concatenate(utt) if utt else np.zeros(0, np.float32))

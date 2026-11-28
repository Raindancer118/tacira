"""One dictation: audio in, typed-text events out. Synchronous; the server runs it on a worker thread."""
import re
from typing import Callable

import numpy as np

from .lexicon import Lexicon
from .postprocess import Composer, Replacements, is_hallucination
from .segmenter import Segmenter, SegmenterConfig

UNDO = {"streich das", "streiche das", "streicht das", "lösch das", "lösche das", "löscht das", "rückgängig"}
MIC_OFF = {"mikrofon aus", "diktat beenden", "diktat stopp", "diktat stop"}


def _as_command(text: str) -> str:
    return re.sub(r"[^\w ]", "", text.lower()).strip()


class Session:
    def __init__(self, transcriber, vad: Callable[[np.ndarray], float], replacements: Replacements | None = None,
                 segmenter_config: SegmenterConfig | None = None, lexicon: Lexicon | None = None):
        self.transcriber, self.vad = transcriber, vad
        self.replacements = replacements or Replacements()
        self.lexicon = lexicon or Lexicon([])
        self.segmenter_config = segmenter_config
        self.restart()

    def restart(self, context: str = "") -> None:
        self.segmenter = Segmenter(self.vad, self.segmenter_config)
        self.composer = Composer(context)

    @staticmethod
    def pcm_to_float(pcm: bytes) -> np.ndarray:
        return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0

    def on_audio(self, audio: np.ndarray, partials: bool = True) -> list[dict]:
        out = []
        for ev in self.segmenter.feed(audio):
            if ev.kind == "start":
                out.append({"type": "speech"})
            elif ev.kind == "partial":
                if partials:
                    r = self.transcriber.transcribe(ev.audio, self.composer.tail(200), final=False)
                    if r.text and not is_hallucination(r.text):
                        out.append({"type": "partial", "text": r.text})
            else:
                out += self._final(ev.audio)
        return out

    def stop(self) -> list[dict]:
        out = []
        for ev in self.segmenter.flush():
            out += self._final(ev.audio)
        return out

    def _final(self, audio: np.ndarray) -> list[dict]:
        if audio is None or len(audio) < 1600:  # under 0.1 s
            return [{"type": "discard"}]
        r = self.transcriber.transcribe(audio, self.composer.tail(200), final=True)
        if not r.text or r.probably_noise or is_hallucination(r.text):
            return [{"type": "discard"}]
        cmd = _as_command(r.text)
        if cmd in UNDO:
            return [{"type": "undo", "chars": self.composer.undo()}]
        if cmd in MIC_OFF:
            return [{"type": "command", "name": "mic_off"}]
        text = self.composer.compose(self.replacements.apply(self.lexicon.correct(r.text)))
        return [{"type": "final", "text": text, "raw": r.text}] if text else [{"type": "discard"}]

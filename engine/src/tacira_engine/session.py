"""One dictation: audio in, typed-text events out. Synchronous; the server runs it on a worker thread."""
import dataclasses
import inspect
import re
from typing import Callable

import numpy as np

from . import orthography
from .lexicon import Lexicon
from .postprocess import Composer, Replacements, is_hallucination, remove_fillers
from .segmenter import SAMPLE_RATE, Segmenter, SegmenterConfig
from .snippets import Snippets, spoken_snippet
from .transcriber import COMMANDS_HINT, build_prompt

PROFILES = ("medizin", "allgemein")
# schnell: the quick model writes the final text too (~0.4 s instead of ~2 s, a few points less accurate)
SPEEDS = ("genau", "schnell")
# a held period is typed once the speaker has been quiet this long
FLUSH_AFTER_S = 1.5

UNDO = {"streich das", "streiche das", "streicht das", "lösch das", "lösche das", "löscht das", "rückgängig"}
MIC_OFF = {"mikrofon aus", "diktat beenden", "diktat stopp", "diktat stop"}


def _as_command(text: str) -> str:
    return re.sub(r"[^\w ]", "", text.lower()).strip()


class Session:
    def __init__(self, transcriber, vad: Callable[[np.ndarray], float], replacements: Replacements | None = None,
                 segmenter_config: SegmenterConfig | None = None, lexicon: Lexicon | None = None,
                 user_lexicon: Lexicon | None = None, snippets: Snippets | None = None):
        """lexicon: everything for the medical profile (bundled + user); user_lexicon: the user's own terms,
        the only ones the general profile corrects towards."""
        self.transcriber, self.vad = transcriber, vad
        self._two_phase = "on_backup" in inspect.signature(transcriber.transcribe).parameters
        self.replacements = replacements or Replacements()
        self.segmenter_config = segmenter_config
        self.update(lexicon, user_lexicon, replacements, snippets)
        self.restart()

    def update(self, lexicon: Lexicon | None = None, user_lexicon: Lexicon | None = None,
               replacements: Replacements | None = None, snippets: Snippets | None = None) -> None:
        """New vocabulary, replacements or snippets from disk; takes effect for the running dictation."""
        self.user_lexicon = user_lexicon or Lexicon([])
        self.medical_lexicon = lexicon or Lexicon([])
        if replacements is not None:
            self.replacements = replacements
        self.snippets = snippets or Snippets()
        if hasattr(self, "profile"):
            self._apply_profile()

    def restart(self, context: str = "", profile: str = "medizin", punctuation: str = "auto",
                spelling: str = "neu", speed: str = "genau") -> None:
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile!r} ({', '.join(PROFILES)})")
        if spelling not in orthography.SPELLINGS:
            raise ValueError(f"unknown spelling {spelling!r} ({', '.join(orthography.SPELLINGS)})")
        if speed not in SPEEDS:
            raise ValueError(f"unknown speed {speed!r} ({', '.join(SPEEDS)})")
        self.spelling, self.speed = spelling, speed
        self.composer = Composer(context, punctuation)  # validates punctuation
        self.segmenter = Segmenter(self.vad, self.segmenter_config)
        self.profile = profile
        self._apply_profile()
        self._quiet_s = 0.0

    def _apply_profile(self) -> None:
        if self.profile == "medizin":
            self.lexicon = self.medical_lexicon
            self._head = "Medizinisches Diktat " + COMMANDS_HINT
            self._terms = self.user_lexicon.prompt_terms(250) + self.medical_lexicon.prompt_terms(150)
        else:
            self.lexicon = self.user_lexicon
            self._head = "Diktat " + COMMANDS_HINT
            self._terms = self.user_lexicon.prompt_terms(400)

    def _prompt(self) -> str:
        return build_prompt(self._head, self._terms, self.composer.tail(200))

    @staticmethod
    def pcm_to_float(pcm: bytes) -> np.ndarray:
        return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0

    def on_audio(self, audio: np.ndarray, partials: bool = True, defer: bool = False) -> list[dict]:
        """defer: finished utterances come back as {"type": "_utterance", "audio": ...} and held
        punctuation as {"type": "_flush"}, for finalize()/flush_pending() on another worker, so the
        live preview does not wait behind the slow final recognition."""
        out = []
        # 100 ms steps, so the silence timer counts only what came after the last utterance
        for i in range(0, len(audio), SAMPLE_RATE // 10):
            out += self._step(audio[i:i + SAMPLE_RATE // 10], partials, defer)
        return out

    def finalize(self, audio: np.ndarray, on_provisional=None) -> list[dict]:
        """on_provisional(event) receives {"type": "provisional", "text": ...} from the quick model
        before the accurate text is known (two-model recognizers only)."""
        return self._final(audio, on_provisional)

    def flush_pending(self) -> list[dict]:
        return self._flush()

    def stop_audio(self) -> list[dict]:
        """Deferred variant of stop(): the open utterance plus a final flush, for the finals worker."""
        out = [{"type": "_utterance", "audio": ev.audio} for ev in self.segmenter.flush()]
        return out + [{"type": "_flush"}]

    def _step(self, audio: np.ndarray, partials: bool, defer: bool = False) -> list[dict]:
        out = []
        for ev in self.segmenter.feed(audio):
            if ev.kind == "start":
                out.append({"type": "speech"})
            elif ev.kind == "partial":
                if partials:
                    r = self.transcriber.transcribe(ev.audio, self._prompt(), final=False)
                    if r.text and not is_hallucination(r.text):
                        out.append({"type": "partial", "text": r.text})
            elif defer:
                self._quiet_s = 0.0
                self._awaiting_flush = True
                out.append({"type": "_utterance", "audio": ev.audio})
            else:
                out += self._final(ev.audio)
        if self.segmenter.in_speech:
            self._quiet_s = 0.0
        else:
            self._quiet_s += len(audio) / SAMPLE_RATE
            if self._quiet_s >= FLUSH_AFTER_S:
                if defer and getattr(self, "_awaiting_flush", False):
                    self._awaiting_flush = False
                    out.append({"type": "_flush"})
                elif not defer and self.composer.has_pending:
                    out += self._flush()
        return out

    def stop(self) -> list[dict]:
        out = []
        for ev in self.segmenter.flush():
            out += self._final(ev.audio)
        return out + self._flush()

    def _flush(self) -> list[dict]:
        mark = self.composer.flush()
        return [{"type": "final", "text": mark, "raw": ""}] if mark else []

    def _final(self, audio: np.ndarray, on_provisional=None) -> list[dict]:
        if audio is None or len(audio) < 1600:  # under 0.1 s
            return [{"type": "discard"}]
        self._quiet_s = 0.0
        if self.speed == "schnell":
            quick = getattr(self.transcriber, "preview", self.transcriber)
            return self._typed_events(quick.transcribe(audio, self._prompt(), final=True))
        shown = []
        kwargs = {}
        if on_provisional and self._two_phase:
            def backup(b):
                text = self._provisional_text(b)
                if text:
                    shown.append(text)
                    on_provisional({"type": "provisional", "text": text})
            kwargs["on_backup"] = backup
        out = self._typed_events(self.transcriber.transcribe(audio, self._prompt(), final=True, **kwargs))
        if shown and out[0]["type"] != "final":
            out.insert(0, {"type": "provisional", "text": ""})  # nothing replaces it: take it back
        return out

    def _provisional_text(self, b) -> str:
        b = dataclasses.replace(b, text=remove_fillers(b.text))
        if not b.text or b.probably_noise or is_hallucination(b.text):
            return ""
        cmd = _as_command(b.text)
        if cmd in UNDO or cmd in MIC_OFF or spoken_snippet(b.text) is not None:
            return ""
        corrected = self.replacements.apply(self.lexicon.correct(b.text))
        return self.composer.preview(orthography.apply(corrected, self.spelling))

    def _typed_events(self, r) -> list[dict]:
        raw = r.text
        r = dataclasses.replace(r, text=remove_fillers(r.text))
        if not r.text or r.probably_noise or is_hallucination(r.text):
            return [{"type": "discard"}]
        cmd = _as_command(r.text)
        if cmd in UNDO:
            return [{"type": "undo", "chars": self.composer.undo()}]
        if cmd in MIC_OFF:
            return [{"type": "command", "name": "mic_off"}]
        wanted = spoken_snippet(r.text)
        if wanted is not None:
            name = self.snippets.find(wanted)
            if name is None:
                return [{"type": "error", "message": f"Textbaustein „{wanted}“ nicht gefunden"}]
            snippet = orthography.apply(self.snippets.get(name), self.spelling)
            return [{"type": "final", "text": self.composer.insert(snippet), "raw": raw}]
        corrected = self.replacements.apply(self.lexicon.correct(r.text, uncertain=r.uncertain))
        text = self.composer.compose(orthography.apply(corrected, self.spelling))
        return [{"type": "final", "text": text, "raw": raw}] if text else [{"type": "discard"}]

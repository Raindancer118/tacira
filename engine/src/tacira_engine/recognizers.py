"""Recognizer back ends. Parakeet is fast enough for live previews on any CPU; Whisper takes a vocabulary prompt."""
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz

from .transcriber import Result

log = logging.getLogger(__name__)

PARAKEET = "nemo-parakeet-tdt-0.6b-v3"
PARAKEET_REPO = "istupakov/parakeet-tdt-0.6b-v3-onnx"
PARAKEET_FILES = ["config.json", "vocab.txt", "nemo128.onnx", "encoder-model.int8.onnx", "decoder_joint-model.int8.onnx"]


def ensure_parakeet(target: Path) -> Path:
    """Downloads the int8 model (~670 MB) once. onnx-asr treats any existing directory as a finished model,
    so the download goes to a side directory (resumable) and only a complete one gets the real name."""
    if (target / "config.json").exists():
        return target
    from huggingface_hub import snapshot_download

    part = target.with_name(target.name + ".part")
    log.info("downloading speech model to %s", target)
    snapshot_download(repo_id=PARAKEET_REPO, allow_patterns=PARAKEET_FILES, local_dir=part)
    part.rename(target)
    return target


class ParakeetRecognizer:
    def __init__(self, model: str = PARAKEET, path: str | None = None):
        import onnx_asr

        if path:
            ensure_parakeet(Path(path))
        self.model = onnx_asr.load_model(model, path, quantization="int8")
        self.lock = threading.Lock()
        log.info("parakeet loaded")

    def transcribe(self, audio: np.ndarray, prompt: str = "", final: bool = True) -> Result:
        with self.lock:
            text = self.model.recognize(audio.astype(np.float32, copy=False))
        return Result(drop_trailing_fragment(text.strip()))


class CanaryRecognizer:
    """NVIDIA Canary-1B-v2 (CC BY 4.0): in benchmarks more accurate on German than Whisper large-v3."""

    def __init__(self, language: str = "de"):
        import onnx_asr

        self.model = onnx_asr.load_model("nemo-canary-1b-v2", quantization="int8")
        self.language = language
        self.lock = threading.Lock()
        log.info("canary loaded")

    def transcribe(self, audio: np.ndarray, prompt: str = "", final: bool = True) -> Result:
        with self.lock:
            text = self.model.recognize(audio.astype(np.float32, copy=False), language=self.language, pnc=True)
        return Result(drop_trailing_fragment(text.strip()))


SHORT_WORDS = {"ja", "zu", "um", "so", "da", "es", "er", "an", "am", "im", "in", "ob", "wo", "du", "ab", "eh", "ok",
               "li", "re", "mg", "ml", "kg", "cm", "mm", "nein", "i", "o"}


def drop_trailing_fragment(text: str) -> str:
    """Parakeet sometimes appends a stray syllable ("... Cholezystolithiasis. Uc") after the last sentence."""
    m = re.search(r"([.?!])\s+(\w{1,2})[.?!]?$", text)
    if m and m.group(2).lower() not in SHORT_WORDS and not m.group(2).isdigit():
        return text[:m.start() + 1]
    return text


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _real_words(words: list[str]) -> list[str]:
    # Parakeet sometimes trails off into fragments like "Uc"; those are not missing words
    return [w for w in words if len(_norm(w)) >= 3 or _norm(w).isdigit()]


def fill_gaps(accurate: str, backup: str) -> str:
    """Whisper (accurate) now and then drops whole words. Words only the backup heard are inserted
    where they belong; where both heard something, the accurate spelling wins."""
    a, b = accurate.split(), backup.split()
    if not a:
        return backup
    if not b:
        return accurate
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [_norm(w) for w in a], [_norm(w) for w in b],
                                               autojunk=False).get_opcodes():
        if op == "insert":
            out += _real_words(b[j1:j2])
        elif op == "replace" and (j2 - j1) > (i2 - i1):
            # more backup words than accurate ones: keep the accurate words, add backup words that
            # match none of them (a misspelled term split in two is not a gap)
            joined = "".join(_norm(w) for w in a[i1:i2])
            extra = _real_words([w for w in b[j1:j2] if fuzz.partial_ratio(_norm(w), joined) < 70])
            out += extra + a[i1:i2] if i1 == 0 else a[i1:i2] + extra
        else:
            out += a[i1:i2]
    return " ".join(out)


def disagreements(accurate: str, backup: str) -> set[str]:
    """Words only one of the two models heard. Words both agree on are almost surely right."""
    a = [_norm(w) for w in accurate.split()]
    b = [_norm(w) for w in backup.split()]
    out = set()
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            out.update(a[i1:i2])
            out.update(b[j1:j2])
    return {w for w in out if w}


class HybridRecognizer:
    """Cheap model for the running preview, accurate model for the text that gets typed,
    cross-checked against the cheap one so nothing spoken gets lost."""

    def __init__(self, preview, final):
        self.preview, self.final = preview, final
        # the cross-check on the CPU model runs while the GPU model works, not after it
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tacira-backup")

    def transcribe(self, audio: np.ndarray, prompt: str = "", final: bool = True, on_backup=None) -> Result:
        """on_backup(result) gets the quick model's text while the accurate one still works, never after."""
        if not final:
            return self.preview.transcribe(audio, prompt, False)
        pending = self._pool.submit(self.preview.transcribe, audio, prompt, True)
        gate, state = threading.Lock(), {"final": False}
        if on_backup:
            def handover(f):
                with gate:
                    if not state["final"] and f.exception() is None:
                        on_backup(f.result())
            pending.add_done_callback(handover)
        r = self.final.transcribe(audio, prompt, True)
        with gate:
            state["final"] = True
        backup = pending.result()
        if r.probably_noise and not backup.text:
            return r
        return Result(fill_gaps(r.text, backup.text), r.no_speech_prob, r.avg_logprob,
                      uncertain=disagreements(r.text, backup.text))


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # broken driver installs raise all sorts of things
        return False


def build(settings):
    choice = settings.recognizer
    if choice == "auto":
        choice = "hybrid" if cuda_available() else "parakeet"
    log.info("recognizer: %s", choice)
    from .config import parakeet_dir

    parakeet = str(parakeet_dir(settings))
    if choice == "parakeet":
        return ParakeetRecognizer(path=parakeet)
    if choice == "canary":
        return HybridRecognizer(ParakeetRecognizer(path=parakeet), CanaryRecognizer(settings.language))
    from .transcriber import Transcriber

    whisper = Transcriber(settings.model, settings.device, settings.compute_type, settings.language)
    if choice == "whisper":
        return whisper
    if choice == "hybrid":
        return HybridRecognizer(ParakeetRecognizer(path=parakeet), whisper)
    raise ValueError(f"unknown recognizer {settings.recognizer!r} (auto, hybrid, whisper, parakeet, canary)")

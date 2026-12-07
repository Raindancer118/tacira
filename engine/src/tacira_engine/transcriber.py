"""faster-whisper wrapper tuned for short dictation utterances."""
import ctypes
import glob
import logging
import os
import site
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

# Whisper emits these for noise; dropping them beats typing nonsense into a patient record.
NO_SPEECH_PROB = 0.6
LOW_LOGPROB = -1.0


@dataclass
class Result:
    text: str
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0
    # lowercase words the recognizers did not agree on; None when there was nothing to compare
    uncertain: set[str] | None = None

    @property
    def probably_noise(self) -> bool:
        return self.no_speech_prob > NO_SPEECH_PROB and self.avg_logprob < LOW_LOGPROB


def preload_cuda_libs() -> None:
    """CTranslate2 needs cuBLAS/cuDNN; the optional pip wheels are not on the loader path by default."""
    for root in site.getsitepackages():
        for pattern in ("cublas/lib/libcublasLt.so.*", "cublas/lib/libcublas.so.*", "cudnn/lib/libcudnn*.so.*"):
            for lib in sorted(glob.glob(os.path.join(root, "nvidia", pattern))):
                try:
                    ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
                except OSError as e:
                    log.debug("could not preload %s: %s", lib, e)


COMMANDS_HINT = "mit gesprochenen Befehlen: Punkt, Komma, Doppelpunkt, neue Zeile, neuer Absatz."


def build_prompt(head: str, vocabulary: list[str], context: str, limit_chars: int = 600) -> str:
    # Whisper only sees the last 224 prompt tokens; the context tail matters most, so it goes last.
    # Naming the spoken commands keeps Whisper from "fixing" them into "komme" or swallowing them.
    if vocabulary:
        head += " Fachbegriffe: " + ", ".join(vocabulary) + "."
    room = max(0, limit_chars - len(context) - 1)
    return (head[:room] + " " + context).strip()


class Transcriber:
    def __init__(self, model: str, device: str = "auto", compute_type: str = "int8_float16",
                 language: str = "de", beam_size: int = 5):
        from faster_whisper import WhisperModel

        if device in ("auto", "cuda"):
            preload_cuda_libs()
        if device == "cpu" and "float16" in compute_type:
            compute_type = "int8"
        self.model = WhisperModel(model, device=device, compute_type=compute_type)
        self.lock = threading.Lock()  # one GPU job at a time, previews use the other model meanwhile
        self.language, self.beam_size = language, beam_size
        log.info("model %s loaded on %s (%s)", model, self.model.model.device, compute_type)

    def transcribe(self, audio: np.ndarray, prompt: str = "", final: bool = True) -> Result:
        with self.lock:
            return self._transcribe(audio, prompt, final)

    def _transcribe(self, audio: np.ndarray, prompt: str, final: bool) -> Result:
        segments, _ = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=self.beam_size if final else 1,
            initial_prompt=prompt or None,
            condition_on_previous_text=False,
            vad_filter=False,  # the segmenter already gated the audio
            without_timestamps=True,
            temperature=0.0 if not final else (0.0, 0.2, 0.4),
        )
        segments = list(segments)
        if not segments:
            return Result("", 1.0, -10.0)
        text = " ".join(s.text.strip() for s in segments).strip()
        return Result(
            text,
            max(s.no_speech_prob for s in segments),
            float(np.mean([s.avg_logprob for s in segments])),
        )


def load_vocabulary(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]

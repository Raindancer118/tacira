"""End-to-end with the real Whisper model and Silero VAD. Skipped when the model is not installed (CI)."""
import os
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from tacira_engine.config import Settings
from tacira_engine.server import build_engine
from tacira_engine.vad import SileroFrameVad

FIXTURE = Path(__file__).parent / "fixtures" / "diktat.wav"
settings = Settings.load()
pytestmark = pytest.mark.skipif(
    not Path(settings.model).exists() or os.environ.get("TACIRA_SKIP_MODEL"), reason="model not installed")


def load_wav(path):
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0


@pytest.fixture(scope="module", params=["hybrid", "parakeet"])
def engine(request):
    s = Settings.load()
    s.recognizer = request.param
    s.vocabulary_file = s.replacements_file = "/nonexistent"
    return build_engine(s)


def engine_name(engine):
    return "hybrid" if type(engine.transcriber).__name__ == "HybridRecognizer" else "parakeet"


def test_vad_separates_speech_from_silence():
    vad, audio = SileroFrameVad(), load_wav(FIXTURE)
    probs = [vad(audio[i:i + 512]) for i in range(0, len(audio) - 512, 512)]
    assert max(probs) > 0.8 and min(probs) < 0.1


def test_live_dictation_end_to_end(engine):
    session = engine.session()
    audio, typed, events = load_wav(FIXTURE), "", []
    start = time.monotonic()
    for i in range(0, len(audio), 1600):  # 100 ms chunks like the client sends
        for ev in session.on_audio(audio[i:i + 1600], partials=i % 8000 == 0):
            events.append(ev)
            if ev["type"] == "final":
                typed += ev["text"]
            elif ev["type"] == "undo":
                typed = typed[:len(typed) - ev["chars"]]
    for ev in session.stop():
        typed += ev.get("text", "")
    elapsed = time.monotonic() - start
    print(f"\n{typed!r}\n{elapsed:.1f}s for {len(audio) / 16000:.1f}s audio")

    assert "thorakalen Schmerzen vor." in typed
    assert "Diagnose: Verdacht auf Cholezystolithiasis." in typed
    if engine_name(engine) == "hybrid":
        # known limit: Parakeet alone hears "Sinushmus", too far from any term to correct safely
        assert "Sinusrhythmus, keine ST-Hebungen." in typed
    assert "Punkt" not in typed and "Komma" not in typed
    assert "Pantoprazol" not in typed, "'Streich das' must remove the last sentence"
    assert typed.endswith(("Cholezystolithiasis.\n\n", "Cholezystolithiasis."))
    assert any(e["type"] == "partial" for e in events)
    assert elapsed < len(audio) / 16000, "must keep up with real time"

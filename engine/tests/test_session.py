import numpy as np

from tacira_engine.postprocess import Replacements
from tacira_engine.segmenter import SAMPLE_RATE, SegmenterConfig
from tacira_engine.session import Session
from tacira_engine.transcriber import Result
from tests.test_segmenter import fake_vad, frames


class ScriptedTranscriber:
    """Returns queued texts for finals and a fixed text for partials."""

    def __init__(self, finals, partial="Zwischenstand"):
        self.finals, self.partial, self.prompts = list(finals), partial, []

    def transcribe(self, audio, prompt="", final=True):
        self.prompts.append(prompt)
        if not final:
            return Result(self.partial)
        return Result(self.finals.pop(0))


def utterance(seconds=1.0):
    return np.concatenate([frames(seconds, True), frames(1.0, False)])


def run(session, *chunks):
    out = []
    for c in chunks:
        out += session.on_audio(c)
    return out


def make(finals, lexicon=None, **kw):
    t = ScriptedTranscriber(finals)
    s = Session(t, fake_vad, Replacements.parse(kw.pop("replacements", "")), SegmenterConfig(**kw), lexicon)
    return s, t


def test_dictation_produces_typed_text():
    s, _ = make(["Der Patient kommt", "mit Fieber Punkt"])
    ev = run(s, utterance(), utterance())
    finals = [e["text"] for e in ev if e["type"] == "final"]
    assert finals == ["Der Patient kommt", " mit Fieber."]


def test_speech_and_partial_events():
    s, _ = make(["Hallo"], partial_interval_ms=300)
    types = [e["type"] for e in run(s, utterance(1.5))]
    assert types[0] == "speech"
    assert "partial" in types
    assert types[-1] == "final"


def test_partials_can_be_skipped():
    s, t = make(["Hallo"], partial_interval_ms=300)
    ev = s.on_audio(utterance(1.5), partials=False)
    assert [e["type"] for e in ev] == ["speech", "final"]
    assert len(t.prompts) == 1


def test_hallucination_is_dropped():
    s, _ = make(["Untertitel im Auftrag des ZDF, 2020"])
    assert [e for e in run(s, utterance()) if e["type"] == "final"] == []


def test_undo_command():
    s, _ = make(["Erster Satz.", "Zweiter Satz.", "Streich das."])
    ev = run(s, utterance(), utterance(), utterance())
    assert ev[-1] == {"type": "undo", "chars": len(" Zweiter Satz.")}


def test_undo_variants():
    for spoken in ["Streicht das.", "Lösche das!", "streich das"]:
        s, _ = make(["Satz.", spoken])
        assert run(s, utterance(), utterance())[-1]["type"] == "undo", spoken


def test_mic_off_command():
    s, _ = make(["Mikrofon aus."])
    assert run(s, utterance())[-1] == {"type": "command", "name": "mic_off"}


def test_replacements_applied():
    s, _ = make(["Zustand nach appendektomy"], replacements="appendektomy => Appendektomie")
    assert run(s, utterance())[-1]["text"] == "Zustand nach Appendektomie"


def test_previous_text_goes_into_prompt():
    s, t = make(["Der Patient kommt.", "Er hat Fieber."])
    run(s, utterance(), utterance())
    assert "Der Patient kommt." in t.prompts[-1]


def test_restart_with_context():
    s, _ = make(["seit gestern Fieber"])
    s.restart(context="Anamnese:\n")
    assert run(s, utterance())[-1]["text"] == "Seit gestern Fieber"


def test_stop_flushes_open_utterance():
    s, _ = make(["noch offen"])
    s.on_audio(frames(1.0, True))
    assert s.stop()[-1] == {"type": "final", "text": "Noch offen", "raw": "noch offen"}


def test_audio_from_int16_bytes():
    s, _ = make(["Hallo"])
    pcm = (utterance() * 32767).astype("<i2").tobytes()
    assert run(s, Session.pcm_to_float(pcm))[-1]["text"] == "Hallo"
    assert SAMPLE_RATE == 16000


def test_lexicon_correction_before_replacements():
    from tacira_engine.lexicon import Lexicon
    s, _ = make(["Therapie mit Pantobrazol Punkt"], lexicon=Lexicon(["Pantoprazol"]),
                replacements="Pantoprazol => Pantoprazol (Pantozol)")
    assert run(s, utterance())[-1]["text"] == "Therapie mit Pantoprazol (Pantozol)."

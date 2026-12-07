import pytest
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


def make(finals, lexicon=None, snippets=None, **kw):
    t = ScriptedTranscriber(finals)
    s = Session(t, fake_vad, Replacements.parse(kw.pop("replacements", "")), SegmenterConfig(**kw), lexicon,
                snippets=snippets)
    return s, t


def typed(events):
    return "".join(e["text"] for e in events if e["type"] == "final")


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
    assert ev[-1] == {"type": "undo", "chars": len(" Zweiter Satz")}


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
    assert "Der Patient kommt" in t.prompts[-1]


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


def test_held_period_arrives_after_longer_silence():
    s, _ = make(["Der Patient kommt."])
    ev = run(s, utterance(), frames(2.0, False))
    assert typed(ev) == "Der Patient kommt."


def test_held_period_arrives_on_stop():
    s, _ = make(["Er hat Fieber."])
    ev = run(s, utterance()) + s.stop()
    assert typed(ev) == "Er hat Fieber."


def test_pause_mid_sentence_gives_no_period():
    s, _ = make(["Der Patient klagt über Fieber und.", "Husten seit gestern."])
    ev = run(s, utterance(), utterance()) + s.stop()
    assert typed(ev) == "Der Patient klagt über Fieber und Husten seit gestern."


def test_spoken_mode_via_restart():
    s, _ = make(["Er kommt, heute.", "Punkt"])
    s.restart(punctuation="spoken")
    assert typed(run(s, utterance(), utterance()) + s.stop()) == "Er kommt heute."


def test_general_profile_skips_medical_lexicon_and_prompt():
    from tacira_engine.lexicon import Lexicon
    s, t = make(["Therapie mit Pantobrazol Punkt"], lexicon=Lexicon(["Pantoprazol"]))
    s.restart(profile="allgemein")
    assert typed(run(s, utterance())) == "Therapie mit Pantobrazol."
    assert "Medizin" not in t.prompts[-1]


def test_medical_profile_is_default_and_prompts_medically():
    s, t = make(["Hallo"])
    run(s, utterance())
    assert "Medizinisches Diktat" in t.prompts[-1]


def test_unknown_profile_or_punctuation_is_rejected():
    import pytest
    s, _ = make([])
    with pytest.raises(ValueError):
        s.restart(profile="kochen")
    with pytest.raises(ValueError):
        s.restart(punctuation="laut")


def test_snippet_is_inserted_literally():
    from tacira_engine.snippets import Snippets
    sn = Snippets.parse("# Knie MRT\nKniegelenk rechts: Kein Erguss.\nMenisken intakt.")
    s, _ = make(["Befund Doppelpunkt", "Baustein Knie MRT."], snippets=sn)
    assert typed(run(s, utterance(), utterance())) == "Befund: Kniegelenk rechts: Kein Erguss.\nMenisken intakt."


def test_snippet_can_be_undone():
    from tacira_engine.snippets import Snippets
    sn = Snippets.parse("# Gruss\nMit freundlichen Grüßen")
    s, _ = make(["Textbaustein Gruß.", "Streich das."], snippets=sn)
    ev = run(s, utterance(), utterance())
    assert ev[-1] == {"type": "undo", "chars": len("Mit freundlichen Grüßen")}


def test_unknown_snippet_reports_error():
    s, _ = make(["Baustein Leber."])
    ev = run(s, utterance())
    assert ev[-1]["type"] == "error"
    assert "Leber" in ev[-1]["message"]


def test_update_resources_applies_to_running_session():
    from tacira_engine.lexicon import Lexicon
    s, _ = make(["Therapie mit Pantobrazol Punkt"])
    s.update(lexicon=Lexicon(["Pantoprazol"]), user_lexicon=Lexicon([]))
    assert typed(run(s, utterance())) == "Therapie mit Pantoprazol."


def test_new_spelling_by_default():
    s, _ = make(["Ich weiß, daß er kommt Punkt"])
    assert typed(run(s, utterance())) == "Ich weiß, dass er kommt."


def test_old_spelling_on_request():
    s, _ = make(["Ich weiß, dass er kommt Punkt"])
    s.restart(spelling="alt")
    assert typed(run(s, utterance())) == "Ich weiß, daß er kommt."


def test_unknown_spelling_rejected():
    import pytest
    s, _ = make([])
    with pytest.raises(ValueError):
        s.restart(spelling="mittel")


class TwoPhase:
    """Like the hybrid recognizer: a quick backup result first, the accurate one later."""

    def __init__(self, quick, accurate):
        self.quick, self.accurate = list(quick), list(accurate)

    def transcribe(self, audio, prompt="", final=True, on_backup=None):
        if not final:
            return Result("Zwischenstand")
        if on_backup:
            on_backup(Result(self.quick.pop(0)))
        return Result(self.accurate.pop(0))


def test_provisional_text_comes_first_and_does_not_change_state():
    s = Session(TwoPhase(["Der Patient komt Punkt", "er hat Fieber"], ["Der Patient kommt Punkt", "er hat Fieber"]),
                fake_vad)
    seen = []
    first = s.finalize(utterance()[:16000], on_provisional=seen.append)
    assert seen == [{"type": "provisional", "text": "Der Patient komt."}]
    assert first[-1]["text"] == "Der Patient kommt."
    seen.clear()
    second = s.finalize(utterance()[:16000], on_provisional=seen.append)
    assert seen == [{"type": "provisional", "text": " Er hat Fieber"}]
    assert second[-1]["text"] == " Er hat Fieber"


def test_provisional_is_cleared_when_final_types_nothing():
    s = Session(TwoPhase(["Untertitel"], ["Untertitel im Auftrag des ZDF"]), fake_vad)
    seen = []
    out = s.finalize(utterance()[:16000], on_provisional=seen.append)
    assert seen == []  # a hallucination is not even shown provisionally
    s = Session(TwoPhase(["Hallo Welt"], ["Streich das"]), fake_vad)
    out = s.finalize(utterance()[:16000], on_provisional=seen.append)
    assert seen == [{"type": "provisional", "text": "Hallo Welt"}]
    assert out[0] == {"type": "provisional", "text": ""}


def test_no_provisional_for_commands():
    s = Session(TwoPhase(["Mikrofon aus"], ["Mikrofon aus"]), fake_vad)
    seen = []
    s.finalize(utterance()[:16000], on_provisional=seen.append)
    assert seen == []


class QuickAndAccurate:
    """Hybrid stand-in: `preview` is the quick model, transcribe() the accurate path."""

    def __init__(self):
        self.preview = ScriptedTranscriber(["schnell erkannt"])
        self.accurate_calls = 0

    def transcribe(self, audio, prompt="", final=True, on_backup=None):
        if final:
            self.accurate_calls += 1
        return Result("genau erkannt")


def test_fast_speed_takes_finals_from_quick_model():
    t = QuickAndAccurate()
    s = Session(t, fake_vad)
    s.restart(profile="allgemein", speed="schnell")
    assert typed(s.finalize(utterance()[:16000])) == "Schnell erkannt"
    assert t.accurate_calls == 0
    s.restart(profile="allgemein", speed="genau")
    assert typed(s.finalize(utterance()[:16000])) == "Genau erkannt"


def test_fast_speed_with_single_model_just_uses_it():
    s, _ = make(["nur ein Modell"])
    s.restart(speed="schnell")
    assert typed(s.finalize(utterance()[:16000])) == "Nur ein Modell"


def test_unknown_speed_rejected():
    s, _ = make([])
    with pytest.raises(ValueError):
        s.restart(speed="turbo")


def test_fillers_never_typed():
    s, _ = make(["Äh, ich wollte, ähm, fragen", "ähm"])
    assert typed(run(s, utterance(), utterance())) == "Ich wollte fragen"

import pytest

from tacira_engine.recognizers import HybridRecognizer, drop_trailing_fragment, fill_gaps
from tacira_engine.transcriber import Result


@pytest.mark.parametrize("accurate, backup, expected", [
    # Whisper dropped the first word
    ("Doppelpunkt, Verdacht auf Cholezystolithiasis, Punkt.",
     "Diagnose. Doppelpunkt. Verdacht auf Kolezostoliciasis.",
     "Diagnose. Doppelpunkt, Verdacht auf Cholezystolithiasis, Punkt."),
    # dropped in the middle
    ("Der Patient kommt mit Fieber.", "Der Patient kommt heute mit Fieber.", "Der Patient kommt heute mit Fieber."),
    # dropped at the end
    ("Therapie mit Ibuprofen", "Therapie mit Ibuprofen dreimal täglich", "Therapie mit Ibuprofen dreimal täglich"),
    # different spelling of the same word is not a gap
    ("Verdacht auf Cholezystolithiasis.", "Verdacht auf Kolezostoliciasis.", "Verdacht auf Cholezystolithiasis."),
    ("Im EKG Sinusrhythmus", "Im EKG Sinus Hötmus", "Im EKG Sinusrhythmus"),
    # backup trails off into a fragment
    ("Verdacht auf Cholezystolithiasis.", "Verdacht auf Kolezostoliciasis. Uc", "Verdacht auf Cholezystolithiasis."),
    # identical
    ("Alles gut.", "Alles gut.", "Alles gut."),
    # backup empty
    ("Alles gut.", "", "Alles gut."),
    # accurate empty: trust the backup
    ("", "Alles gut.", "Alles gut."),
])
def test_fill_gaps(accurate, backup, expected):
    assert fill_gaps(accurate, backup) == expected


class Fixed:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def transcribe(self, audio, prompt="", final=True):
        self.calls += 1
        return Result(self.text)


def test_hybrid_uses_preview_model_for_partials_only():
    fast, slow = Fixed("schnell"), Fixed("genau")
    h = HybridRecognizer(fast, slow)
    assert h.transcribe(None, final=False).text == "schnell"
    assert slow.calls == 0


def test_hybrid_final_fills_gaps_from_preview_model():
    h = HybridRecognizer(Fixed("Der Patient kommt heute"), Fixed("Patient kommt heute"))
    assert h.transcribe(None, final=True).text == "Der Patient kommt heute"


@pytest.mark.parametrize("text, expected", [
    ("Verdacht auf Cholezystolithiasis. Uc", "Verdacht auf Cholezystolithiasis."),
    ("Wie geht es? Ja.", "Wie geht es? Ja."),
    ("Dosis erhöht. 5", "Dosis erhöht. 5"),
    ("Alles gut", "Alles gut"),
])
def test_drop_trailing_fragment(text, expected):
    assert drop_trailing_fragment(text) == expected


class Slow:
    def __init__(self, text, seconds):
        self.text, self.seconds = text, seconds

    def transcribe(self, audio, prompt="", final=True):
        import time
        time.sleep(self.seconds)
        return Result(self.text)


def test_hybrid_runs_both_models_in_parallel():
    import time
    h = HybridRecognizer(Slow("Der Patient kommt", 0.4), Slow("Der Patient kommt", 0.5))
    t0 = time.monotonic()
    assert h.transcribe(None, final=True).text == "Der Patient kommt"
    assert time.monotonic() - t0 < 0.8


def test_disagreements_mark_only_words_the_models_heard_differently():
    from tacira_engine.recognizers import disagreements
    assert disagreements("Verdacht auf Schallleitungsstörrung.", "Verdacht auf Schall Leitungsstörung.") == \
        {"schallleitungsstörrung", "schall", "leitungsstörung"}
    assert disagreements("Der Patient kommt.", "Der Patient kommt.") == set()


def test_hybrid_reports_uncertain_words():
    h = HybridRecognizer(Fixed("Der Patient kommt heite"), Fixed("Der Patient kommt heute"))
    assert h.transcribe(None, final=True).uncertain == {"heute", "heite"}


def test_hybrid_hands_out_backup_before_the_accurate_result():
    order = []
    h = HybridRecognizer(Slow("schnell", 0.05), Slow("genau", 0.3))
    r = h.transcribe(None, final=True, on_backup=lambda b: order.append(("backup", b.text)))
    order.append(("final", r.text))
    assert order[0] == ("backup", "schnell")
    assert order[-1][0] == "final"


def test_parakeet_download_lands_complete_or_not_at_all(tmp_path, monkeypatch):
    import huggingface_hub

    from tacira_engine.recognizers import ensure_parakeet

    calls = []

    def fake_download(repo_id, allow_patterns, local_dir):
        calls.append((repo_id, allow_patterns))
        if len(calls) == 1:
            (tmp_path / "parakeet.part").mkdir()
            raise OSError("network gone")
        (tmp_path / "parakeet.part" / "config.json").write_text("{}")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_download)
    target = tmp_path / "parakeet"
    with pytest.raises(OSError):
        ensure_parakeet(target)
    assert not target.exists(), "a broken download must not look like a model"
    assert ensure_parakeet(target) == target
    assert (target / "config.json").exists()
    assert ensure_parakeet(target) == target and len(calls) == 2, "an existing model is not fetched again"
    assert "encoder-model.int8.onnx" in calls[0][1]

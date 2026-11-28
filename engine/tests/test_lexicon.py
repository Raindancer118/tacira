import pytest

from dictum_engine.lexicon import Lexicon, koelner_phonetik


@pytest.mark.parametrize("word, code", [
    ("Müller", "657"),
    ("Meier", "67"),
    ("Mayr", "67"),
    ("Wikipedia", "3412"),
    ("Breschnew", "17863"),
    ("Thorakal", "2745"),
    ("Torakal", "2745"),
])
def test_koelner_phonetik(word, code):
    assert koelner_phonetik(word) == code


LEX = Lexicon(["rhythmisch", "Cholezystolithiasis", "Pantoprazol", "thorakal", "Sinusrhythmus", "Appendektomie",
               "Metoprolol", "Ibuprofen", "Koma"])


@pytest.mark.parametrize("raw, fixed", [
    ("Verdacht auf Kolezostoliciasis.", "Verdacht auf Cholezystolithiasis."),
    ("Verdacht auf Kolezystolitiasis", "Verdacht auf Cholezystolithiasis"),
    ("Pantobrazol 40 mg", "Pantoprazol 40 mg"),
    ("mit torakalen Schmerzen", "mit thorakalen Schmerzen"),
    ("Torakale Schmerzen", "Thorakale Schmerzen"),
    ("Zustand nach Apendektomie", "Zustand nach Appendektomie"),
    ("Metoprolohl 47,5", "Metoprolol 47,5"),
    ("Im EKG Sinus Rhythmus", "Im EKG Sinusrhythmus"),
    ("Im EKG Sinus Hötmus, keine", "Im EKG Sinusrhythmus, keine"),
    ("Im EKG Sinus-Hhythmus", "Im EKG Sinusrhythmus"),
    ("Verdacht auf Kulitzus Doliciasis.", "Verdacht auf Cholezystolithiasis."),
])
def test_corrects_misheard_terms(raw, fixed):
    assert LEX.correct(raw) == fixed


@pytest.mark.parametrize("text", [
    "Der Patient stellt sich mit seit drei Tagen bestehenden Schmerzen vor.",
    "Im EKG Sinusrhythmus, keine ST-Hebungen.",
    "Pantoprazol 40 mg einmal täglich",
    "Das Komma steht richtig",       # short words stay untouched
    "Patientin berichtet über Kopfschmerzen",
    "Der Rhythmus ist regelmäßig",
])
def test_leaves_correct_text_alone(text):
    assert LEX.correct(text) == text


def test_terms_for_prompt_are_limited():
    assert len(", ".join(LEX.prompt_terms(30))) <= 30


def test_bundled_lexicon_loads():
    lex = Lexicon.bundled()
    assert len(lex) > 200
    assert lex.correct("Verdacht auf Kolezystolitiasis") == "Verdacht auf Cholezystolithiasis"

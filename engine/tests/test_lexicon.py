import pytest

from tacira_engine.lexicon import Lexicon, koelner_phonetik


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


def test_multi_word_terms_terminate_and_stay_unchanged():
    # regression: joining "Diabetes" + "mellitus" matched the term itself and looped forever
    lex = Lexicon(["Diabetes mellitus", "Colitis ulcerosa", "Sinusrhythmus"])
    assert lex.correct("Diabetes mellitus Typ 2 und Colitis ulcerosa") == "Diabetes mellitus Typ 2 und Colitis ulcerosa"
    assert lex.correct("Sinus Rhythmus bei Diabetes mellitus") == "Sinusrhythmus bei Diabetes mellitus"


def test_bundled_lexicon_handles_its_own_multi_word_terms():
    lex = Lexicon.bundled()
    for term in [t for t in lex.terms if " " in t]:
        assert lex.correct(term) == term


def test_join_even_when_one_part_is_a_known_word():
    lex = Lexicon(["Myokard", "Myokardinfarkt"])
    assert lex.correct("Myokard Infarkt") == "Myokardinfarkt"
    assert lex.correct("Z. n. Myokard-Infarkt") == "Z. n. Myokardinfarkt"
    # with a known part only exact compounds: never flip the meaning
    assert lex.correct("Myokard intakt") == "Myokard intakt"

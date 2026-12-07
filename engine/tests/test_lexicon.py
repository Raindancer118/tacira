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


# Ordinary German that must come out unchanged however large the medical vocabulary gets.
EVERYDAY = [
    "Der Patient stellt sich mit seit drei Tagen bestehenden Schmerzen vor.",
    "Die Patientin berichtet über Kopfschmerzen, Übelkeit und Erbrechen seit gestern Abend.",
    "Wir empfehlen eine Kontrolle beim Hausarzt in zwei Wochen sowie ausreichende Flüssigkeitszufuhr.",
    "Laborchemisch zeigte sich eine Erhöhung der Entzündungsparameter bei unauffälligem Blutbild.",
    "Entlassung in die häusliche Umgebung in gutem Allgemeinzustand.",
    "Die Wiedervorstellung erfolgt bei Beschwerdepersistenz oder Verschlechterung.",
    "Der Rhythmus ist regelmäßig, die Herztöne sind rein.",
    "Es bestehen keine Allergien, die Medikation wird unverändert fortgeführt.",
    "In dieser Arbeit wird untersucht, wie sich hybride Arbeitsmodelle auf die Zusammenarbeit auswirken.",
    "Die Ergebnisse zeigen, dass die Produktivität nicht sinkt, solange klare Regeln bestehen.",
    "Einschränkend ist anzumerken, dass die Stichprobe klein war und weitere Untersuchungen folgen sollten.",
    "Sehr geehrte Damen und Herren, vielen Dank für Ihre schnelle Rückmeldung.",
    "Den Termin am Dienstag kann ich gerne wahrnehmen, am Mittwoch leider nicht.",
    "Gemäß der Definition lassen sich Wettbewerbsvorteile durch Kostenführerschaft erzielen.",
    "Morgen fahre ich mit dem Fahrrad zur Arbeit, wenn das Wetter mitspielt.",
    "Die Besprechung wurde verschoben, weil mehrere Kollegen erkrankt sind.",
    "Bitte schicken Sie mir die Unterlagen bis Freitag zu.",
    "Das Wochenende verbringen wir bei meinen Eltern an der Nordsee.",
    "Die Software speichert alle Einstellungen automatisch auf dem Rechner.",
    "Zur Beantwortung der Forschungsfrage wurden zwanzig Interviews geführt und ausgewertet.",
    "Der Unterschied zwischen beiden Gruppen war statistisch nicht signifikant.",
    "Nach dem Mittagessen gehen wir noch kurz spazieren.",
    "Die Behandlung erfolgte ambulant, eine stationäre Aufnahme war nicht notwendig.",
    "Bei Rückfragen stehe ich Ihnen jederzeit gerne zur Verfügung.",
    "Er arbeitet seit Jahren als Entwickler und programmiert hauptsächlich in Java.",
]


@pytest.mark.parametrize("sentence", EVERYDAY)
def test_bundled_lexicon_leaves_ordinary_german_alone(sentence):
    assert Lexicon.bundled().correct(sentence) == sentence


def test_bundled_lexicon_is_fast_enough_for_live_use():
    import time
    lex = Lexicon.bundled()
    text = " ".join(EVERYDAY[:6])
    lex.correct(text)  # warm-up
    t0 = time.perf_counter()
    lex.correct(text)
    assert time.perf_counter() - t0 < 0.1


def test_bundled_lexicon_knows_icd_terms():
    lex = Lexicon.bundled()
    assert len(lex) > 10_000
    # ICD words are correction targets only where the recognizers disagreed
    assert lex.correct("Verdacht auf Schallleitungsstörrung", uncertain={"schallleitungsstörrung"}) == \
        "Verdacht auf Schallleitungsstörung"
    assert lex.correct("Verdacht auf Schallleitungsstörrung") == "Verdacht auf Schallleitungsstörrung"


def test_icd_words_are_protected_from_curated_corrections():
    # "Kolitis" is curated; "Colitis" is an ICD word and must not be bent towards it
    assert Lexicon.bundled().correct("Colitis") == "Colitis"


@pytest.mark.parametrize("sentence", EVERYDAY)
def test_ordinary_german_survives_even_when_all_words_are_uncertain(sentence):
    import re
    uncertain = {w.lower() for w in re.findall(r"\w+", sentence)}
    assert Lexicon.bundled().correct(sentence, uncertain=uncertain) == sentence

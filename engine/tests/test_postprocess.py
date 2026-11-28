import pytest

from tacira_engine.postprocess import Composer, Replacements, apply_spoken_commands, is_hallucination


@pytest.mark.parametrize("raw, expected", [
    ("Patient klagt über Schmerzen Punkt", "Patient klagt über Schmerzen."),
    ("Patient klagt über Schmerzen, Punkt.", "Patient klagt über Schmerzen."),
    ("Befund Doppelpunkt unauffällig", "Befund: unauffällig"),
    ("Schmerzen Komma Fieber Komma Husten", "Schmerzen, Fieber, Husten"),
    ("wie geht es Ihnen Fragezeichen", "wie geht es Ihnen?"),
    ("Diagnose neue Zeile Therapie", "Diagnose\nTherapie"),
    ("Anamnese. Neuer Absatz. Befund", "Anamnese.\n\nBefund"),
    ("Punkt eins ist erledigt", "Punkt eins ist erledigt"),
    ("der wichtigste Punkt ist", "der wichtigste Punkt ist"),
    ("das ist ein Punkt der Kritik", "das ist ein Punkt der Kritik"),
    ("Klammer auf links Klammer zu", "(links)"),
    ("Z. n. Appendektomie Punkt", "Z. n. Appendektomie."),
    ("Dosis 2,5 mg Punkt", "Dosis 2,5 mg."),
    ("Ende Punkt neuer Absatz nächster Satz", "Ende.\n\nNächster Satz"),
    ("Diagnose-Doppelpunkt-Verdacht auf Ileus", "Diagnose: Verdacht auf Ileus"),
    ("Neue Absatztherapie mit Ibuprofen", "\n\nTherapie mit Ibuprofen"),
    ("Befund neue Zeilenende", "Befund\nEnde"),
    ("Sinusrhythmus Komma, keine Hebungen", "Sinusrhythmus, keine Hebungen"),
])
def test_spoken_commands(raw, expected):
    assert apply_spoken_commands(raw) == expected


def test_sentence_start_is_capitalized_after_period():
    assert apply_spoken_commands("erstens Punkt zweitens") == "erstens. Zweitens"


@pytest.mark.parametrize("text", [
    "Untertitel im Auftrag des ZDF, 2017",
    "Untertitel der Amara.org-Community",
    "Vielen Dank fürs Zuschauen!",
    "Danke fürs Zuhören.",
    "Copyright WDR 2021",
    "...",
    "",
    "  ",
])
def test_known_hallucinations_are_detected(text):
    assert is_hallucination(text)


@pytest.mark.parametrize("text", [
    "Vielen Dank für die Überweisung des Patienten.",
    "Der Patient bedankt sich.",
    "Ja.",
])
def test_real_text_is_not_a_hallucination(text):
    assert not is_hallucination(text)


def test_replacements_are_case_insensitive_whole_words():
    r = Replacements.parse("Appendektomy => Appendektomie\n# Kommentar\n\nZ.n. => Z. n.\n")
    assert r.apply("Zustand nach appendektomy gestern") == "Zustand nach Appendektomie gestern"
    assert r.apply("Z.n. OP") == "Z. n. OP"
    assert r.apply("Appendektomyxyz") == "Appendektomyxyz"


def test_replacements_ignore_malformed_lines():
    r = Replacements.parse("kein pfeil hier\n=> leer\nok => gut")
    assert r.apply("ok") == "gut"


class TestComposer:
    def test_first_text_has_no_leading_space(self):
        c = Composer()
        assert c.compose("Der Patient kommt.") == "Der Patient kommt."

    def test_following_text_gets_space(self):
        c = Composer()
        c.compose("Der Patient kommt.")
        assert c.compose("Er hat Fieber.") == " Er hat Fieber."

    def test_after_newline_no_space_and_capitalized(self):
        c = Composer()
        c.compose("Befund neuer Absatz")
        assert c.compose("unauffällig") == "Unauffällig"

    def test_after_sentence_end_capitalized(self):
        c = Composer()
        c.compose("Erster Satz.")
        assert c.compose("zweiter Satz") == " Zweiter Satz"

    def test_leading_punctuation_attaches_without_space(self):
        c = Composer()
        c.compose("Schmerzen")
        assert c.compose("Punkt") == "."

    def test_context_seeds_state(self):
        c = Composer(context="Anamnese:\n")
        assert c.compose("seit zwei Tagen Fieber") == "Seit zwei Tagen Fieber"

    def test_undo_returns_length_of_last_insert(self):
        c = Composer()
        c.compose("Erster Satz.")
        c.compose("Zweiter Satz.")
        assert c.undo() == len(" Zweiter Satz.")
        assert c.compose("Neu.") == " Neu."

    def test_undo_without_history_is_zero(self):
        assert Composer().undo() == 0

    def test_tail_for_prompt(self):
        c = Composer()
        c.compose("a" * 300)
        assert len(c.tail(200)) == 200

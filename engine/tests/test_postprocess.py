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
    # a capitalized word between determiner and command is a noun, not an adjective
    ("kein Fieber Komma keine Reisen", "kein Fieber, keine Reisen"),
    ("ein wichtiges Komma fehlt", "ein wichtiges Komma fehlt"),
    # the recognizer glued the spoken "Punkt" onto the word before
    ("seit gestern Fieberpunkt keine Übelkeit", "seit gestern Fieber. Keine Übelkeit"),
    ("ein Schmerzpunkt am Knie", "ein Schmerzpunkt am Knie"),
    ("Abdomen weichpunkt", "Abdomen weich."),
    ("zu diesem Zeitpunkt unauffällig", "zu diesem Zeitpunkt unauffällig"),
    ("der Schwerpunkt liegt", "der Schwerpunkt liegt"),
    ("Druckpunkt am McBurney", "Druckpunkt am McBurney"),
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
    # spoken "Punkt" is typed at once; held model periods are covered in TestAutoPunctuation
    def test_first_text_has_no_leading_space(self):
        c = Composer()
        assert c.compose("Der Patient kommt Punkt") == "Der Patient kommt."

    def test_following_text_gets_space(self):
        c = Composer()
        c.compose("Der Patient kommt Punkt")
        assert c.compose("Er hat Fieber Punkt") == " Er hat Fieber."

    def test_after_newline_no_space_and_capitalized(self):
        c = Composer()
        c.compose("Befund neuer Absatz")
        assert c.compose("unauffällig") == "Unauffällig"

    def test_after_sentence_end_capitalized(self):
        c = Composer()
        c.compose("Erster Satz Punkt")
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
        c.compose("Erster Satz Punkt")
        c.compose("Zweiter Satz Punkt")
        assert c.undo() == len(" Zweiter Satz.")
        assert c.compose("Neu Punkt") == " Neu."

    def test_undo_without_history_is_zero(self):
        assert Composer().undo() == 0

    def test_tail_for_prompt(self):
        c = Composer()
        c.compose("a" * 300)
        assert len(c.tail(200)) == 200


class TestAutoPunctuation:
    """Model punctuation at a pause is held back until it is clear whether the sentence goes on."""

    def test_period_before_pause_is_held_back(self):
        c = Composer()
        assert c.compose("Der Patient kommt mit.") == "Der Patient kommt mit"
        assert c.has_pending

    def test_separable_particle_ends_a_sentence(self):
        c = Composer()
        c.compose("Der Patient stellt sich vor.")
        assert c.compose("Er hat Fieber.") == ". Er hat Fieber"

    def test_sentence_continues_after_function_word(self):
        c = Composer()
        c.compose("Der Patient klagt über Schmerzen und.")
        assert c.compose("Fieber seit gestern.") == " Fieber seit gestern"
        assert c.flush() == "."

    def test_new_sentence_gets_the_period(self):
        c = Composer()
        c.compose("Der Patient kommt.")
        assert c.compose("Er hat Fieber.") == ". Er hat Fieber"
        assert c.flush() == "."

    def test_lowercase_continuation_drops_the_period(self):
        c = Composer()
        c.compose("Er kommt heute.")
        assert c.compose("weil er Fieber hat.") == " weil er Fieber hat"

    def test_spoken_period_is_typed_at_once(self):
        c = Composer()
        assert c.compose("Der Patient kommt Punkt") == "Der Patient kommt."
        assert not c.has_pending

    def test_question_mark_is_never_held(self):
        assert Composer().compose("Wie geht es Ihnen?") == "Wie geht es Ihnen?"

    def test_flush_after_function_word_adds_nothing(self):
        c = Composer()
        c.compose("Therapie mit Ibuprofen und.")
        assert c.flush() == ""

    def test_undo_keeps_earlier_period(self):
        c = Composer()
        c.compose("Erster Satz.")
        c.compose("Zweiter Satz.")
        assert c.undo() == len(" Zweiter Satz")
        assert not c.has_pending
        assert c.compose("Neu.") == " Neu"


class TestSpokenPunctuation:
    """Dragon style: only spoken punctuation counts, the model's own marks are dropped."""

    def test_model_punctuation_removed(self):
        c = Composer(punctuation="spoken")
        assert c.compose("Der Patient kommt, mit Fieber.") == "Der Patient kommt mit Fieber"

    def test_spoken_commands_still_work(self):
        c = Composer(punctuation="spoken")
        assert c.compose("Befund Doppelpunkt unauffällig Punkt") == "Befund: unauffällig."

    def test_abbreviations_and_numbers_survive(self):
        c = Composer(punctuation="spoken")
        assert c.compose("z. B. 2,5 mg Ibuprofen.") == "Z. B. 2,5 mg Ibuprofen"

    def test_nothing_is_held_back(self):
        c = Composer(punctuation="spoken")
        c.compose("Erster Satz.")
        assert not c.has_pending


@pytest.mark.parametrize("raw, expected", [
    ("Ich, äh, wollte fragen", "Ich wollte fragen"),
    ("Ähm, der Termin passt", "der Termin passt"),
    ("Das ist ähm gut. Öhm, danke.", "Das ist gut. danke."),
    ("Wir hm brauchen mhm mehr Zeit", "Wir brauchen mehr Zeit"),
    ("Ich ich habe das gelesen", "Ich habe das gelesen"),
    ("Wir haben haben es", "Wir haben es"),
    # legitimate doubles stay: relative pronoun after article, polite Sie plus sie, digits
    ("Die Frau, die die Tür öffnet", "Die Frau, die die Tür öffnet"),
    ("Haben Sie sie gesehen", "Haben Sie sie gesehen"),
    ("Durchwahl eins eins zwei", "Durchwahl eins eins zwei"),
    ("Zimmer 3 3", "Zimmer 3 3"),
    ("Ähnlich wie Ähre", "Ähnlich wie Ähre"),
    # Parakeet writes German hesitations the English way; "um" stays, it is a German word
    ("Mir ist uh ein Termin dazwischengekommen. Uh.", "Mir ist ein Termin dazwischengekommen."),
    ("Wir treffen uns um drei", "Wir treffen uns um drei"),
])
def test_remove_fillers(raw, expected):
    from tacira_engine.postprocess import remove_fillers
    assert remove_fillers(raw) == expected


def test_only_fillers_leaves_nothing():
    from tacira_engine.postprocess import remove_fillers
    assert remove_fillers("Äh, ähm.") == ""

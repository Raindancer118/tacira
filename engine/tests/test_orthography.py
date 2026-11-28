import pytest

from tacira_engine.orthography import to_new, to_old


@pytest.mark.parametrize("old, new", [
    ("Ich weiß, daß er kommt.", "Ich weiß, dass er kommt."),
    ("Er muß, sie mußte, ihr müßt", "Er muss, sie musste, ihr müsst"),
    ("Der Abschluß des Prozesses", "Der Abschluss des Prozesses"),
    ("Das läßt sich machen, er paßt auf.", "Das lässt sich machen, er passt auf."),
    ("Kein Streß, nur Genuß.", "Kein Stress, nur Genuss."),
    ("Daß", "Dass"),
])
def test_old_to_new(old, new):
    assert to_new(old) == new


@pytest.mark.parametrize("text", [
    "Maß, Fuß, Gruß, groß, Straße, heißen, Spaß",   # long vowel: ß stays
    "Wasser, Masse, Klasse, essen",
])
def test_new_spelling_leaves_correct_words(text):
    assert to_new(text) == text


@pytest.mark.parametrize("new, old", [
    ("dass", "daß"),
    ("Der Fluss fließt.", "Der Fluß fließt."),
    ("Sie musste, er wusste, das passt.", "Sie mußte, er wußte, das paßt."),
    ("Die Schlussfolgerung", "Die Schlußfolgerung"),
    ("Wasser, Masse, essen", "Wasser, Masse, essen"),
    ("Kein Stress.", "Kein Streß."),
    ("Prozesse und ein Prozess", "Prozesse und ein Prozeß"),
])
def test_new_to_old(new, old):
    assert to_old(new) == old


def test_capitalized_SS_and_acronyms_untouched():
    assert to_old("SS-Zeit, ISS, CSS") == "SS-Zeit, ISS, CSS"


def test_round_trip_common_words():
    for w in ["dass", "muss", "Fluss", "Schluss", "lässt", "passt", "Stress"]:
        assert to_new(to_old(w)) == w

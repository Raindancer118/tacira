from tacira_engine.snippets import Snippets


SOURCE = """# Knie MRT
Kniegelenk rechts: Kein Erguss.
Menisken intakt.

# Normalbefund Thorax
Herz und Lunge unauffällig.
"""


def test_parse_blocks_keep_inner_newlines():
    s = Snippets.parse(SOURCE)
    assert s.names() == ["Knie MRT", "Normalbefund Thorax"]
    assert s.get("Knie MRT") == "Kniegelenk rechts: Kein Erguss.\nMenisken intakt."


def test_spoken_name_matches_loosely():
    s = Snippets.parse(SOURCE)
    assert s.find("knie mrt") == "Knie MRT"
    assert s.find("Knie-MRT.") == "Knie MRT"
    assert s.find("normalbefund torax") == "Normalbefund Thorax"
    assert s.find("Leber") is None


def test_text_before_first_heading_is_ignored():
    assert Snippets.parse("lose Zeile\n# A\ntext").names() == ["A"]


def test_empty_source():
    assert Snippets.parse("").names() == []

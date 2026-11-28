from tacira_engine.bench import format_score, normalize, term_recall, wer


def test_normalize_ignores_case_punctuation_and_line_breaks():
    assert normalize("Befund:\n\nDer Patient, 47-jährig.") == ["befund", "der", "patient", "siebenundvierzig", "jährig"]


def test_numbers_and_number_words_compare_equal():
    assert normalize("vierzig Milligramm, 3 bis 4 mal") == normalize("40 Milligramm, drei bis vier Mal")
    assert normalize("47-jähriger") == normalize("siebenundvierzig-jähriger")


def test_normalize_keeps_decimal_numbers():
    assert normalize("Dosis 2,5 mg.") == ["dosis", "2,5", "mg"]


def test_wer():
    assert wer("der patient kommt", "der patient kommt") == 0.0
    assert wer("der patient kommt heute", "der patient kommt") == 0.25
    assert wer("a b", "a x y") == 1.0  # one substitution, one insertion over two words


def test_term_recall_case_insensitive_and_counts_each_term_once():
    terms = ["Myokardinfarkt", "Metformin", "Diabetes mellitus Typ 2"]
    hyp = "Z. n. myokardinfarkt, unter Metformin. Diabetes mellitus Typ 2."
    assert term_recall(terms, hyp) == (3, 3, [])
    assert term_recall(terms, "nur Metformin") == (1, 3, ["Myokardinfarkt", "Diabetes mellitus Typ 2"])


def test_format_score_counts_colons_paragraphs_commas():
    ref = "Befund: unauffällig.\n\nDiagnose: keine, alles gut."
    assert format_score(ref, ref) == 1.0
    assert format_score(ref, "Befund unauffällig Diagnose keine alles gut") == 0.0
    assert 0 < format_score(ref, "Befund: unauffällig. Diagnose: keine alles gut.") < 1

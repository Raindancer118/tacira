"""Turns raw recognizer text into what gets typed: spoken punctuation, replacements, spacing and casing."""
import copy
import re
from dataclasses import dataclass, field

# Longer phrases first so "neuer Absatz" wins over a single-word match.
COMMANDS: list[tuple[str, str]] = [
    ("neuer absatz", "\n\n"),
    ("neue zeile", "\n"),
    ("klammer auf", "("),
    ("klammer zu", ")"),
    ("anführungszeichen auf", "„"),
    ("anführungszeichen zu", "“"),
    ("doppelpunkt", ":"),
    ("semikolon", ";"),
    ("strichpunkt", ";"),
    ("fragezeichen", "?"),
    ("ausrufezeichen", "!"),
    ("schrägstrich", "/"),
    ("bindestrich", "-"),
    ("gedankenstrich", " – "),
    ("komma", ","),
    ("punkt", "."),
]
# "der wichtigste Punkt", "ein Punkt der Kritik": a determiner (optionally plus adjective) makes it a noun.
DETERMINERS = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "eines", "jeder",
               "jeden", "jedem", "dieser", "diesen", "diesem", "kein", "keinen", "keinem", "welcher", "welchen"}
NOUN_ONLY = {"punkt", "komma"}  # the others are never ordinary nouns in a dictation
# A period after these does not end a sentence.
ABBREVIATIONS = {"z", "b", "n", "a", "u", "d", "h", "v", "o", "s", "ca", "bzw", "ggf", "inkl", "evtl", "vgl",
                 "dr", "med", "prof", "nr", "re", "li", "bds", "li", "tbl", "mg", "ml", "std", "min", "max", "zn", "va"}

_OPENING = "(„"
_CLOSING = ".,:;?!)“"


def _command_regex():
    alts = "|".join(re.escape(p).replace(r"\ ", r"\s+") for p, s in COMMANDS if "\n" not in s)
    # Line commands also match glued to the next word ("Neue Absatztherapie"), Fugen-n included.
    lines = r"neue[rn]?\s+absatz|neue\s+zeile(?:n(?=[a-zäöü]))?"
    # captures punctuation the recognizer put around the command ("Schmerzen, Punkt.", "Diagnose-Doppelpunkt-")
    return re.compile(rf"([,.;:!?]?)[\s-]*(?:\b({alts})\b|\b({lines}))-?[,.;:!?]?", re.IGNORECASE)


_CMD = _command_regex()
_MAP = {p: s for p, s in COMMANDS}


def _command_text(m: re.Match) -> tuple[str, str]:
    if m.group(3):
        return ("absatz", "\n\n") if "absatz" in m.group(3).lower() else ("zeile", "\n")
    phrase = re.sub(r"\s+", " ", m.group(2).lower())
    return phrase, _MAP[phrase]


def _is_noun(prefix: str) -> bool:
    """Is a following "Punkt"/"Komma" the noun ("der wichtigste Punkt") rather than the command?"""
    words = re.findall(r"\w+", prefix)[-2:]
    if not words:
        return False
    if words[-1].lower() in DETERMINERS:
        return True
    # determiner + inflected adjective; a capitalized middle word is a noun ("kein Fieber Komma")
    return (len(words) == 2 and words[0].lower() in DETERMINERS and words[1].islower()
            and words[1].endswith(("e", "er", "en", "em", "es")))


# Real compounds ending in "punkt"; anything else ending in "punkt" is a word with the spoken command glued on.
PUNKT_COMPOUNDS = {
    "zeitpunkt", "schwerpunkt", "standpunkt", "mittelpunkt", "höhepunkt", "ausgangspunkt", "gesichtspunkt",
    "anhaltspunkt", "schnittpunkt", "endpunkt", "druckpunkt", "messpunkt", "wendepunkt", "tiefpunkt",
    "siedepunkt", "gefrierpunkt", "treffpunkt", "brennpunkt", "kontrapunkt", "nullpunkt", "knotenpunkt",
    "bezugspunkt", "blickpunkt", "triggerpunkt", "schmerzpunkt", "akupunkturpunkt", "messzeitpunkt",
    "startpunkt", "zielpunkt", "kernpunkt", "streitpunkt", "programmpunkt", "tagesordnungspunkt",
    "doppelpunkt", "strichpunkt", "angelpunkt", "drehpunkt", "fixpunkt", "eckpunkt",
    "kritikpunkt", "pluspunkt", "minuspunkt", "schlusspunkt", "einstichpunkt", "untersuchungszeitpunkt",
    "aufnahmezeitpunkt", "entlassungszeitpunkt", "wendezeitpunkt",
}
_GLUED_PUNKT = re.compile(r"\b(\w{3,}?)punkt\b", re.IGNORECASE)


def _split_glued_punkt(text: str) -> str:
    def split(m: re.Match) -> str:
        word = m.group(0)
        low = word.lower()
        if low in PUNKT_COMPOUNDS or any(low.endswith(c) for c in PUNKT_COMPOUNDS if len(c) > 6):
            return word
        return m.group(1) + " Punkt"
    return _GLUED_PUNKT.sub(split, text)


def ends_sentence(text: str) -> bool:
    t = text.rstrip(" ")
    if not t.strip() or t.endswith("\n"):
        return True
    if t[-1] in "?!":
        return True
    if t[-1] != ".":
        return False
    word = re.search(r"(\w*)\.$", t).group(1).lower()
    return not (word in ABBREVIATIONS or word.isdigit() or len(word) == 1)


def apply_spoken_commands(text: str, context: str = "") -> str:
    """context is what was typed before, so a lone "Punkt" after "Schmerzen" still counts as punctuation."""
    text = _split_glued_punkt(text)
    out, pos = [], 0
    for m in _CMD.finditer(text):
        phrase, typed = _command_text(m)
        before = text[pos:m.start()]
        prefix = context + "".join(out) + before
        if phrase in NOUN_ONLY and (ends_sentence(prefix) or _is_noun(prefix)):
            continue
        out.append(before)
        if "\n" in typed:
            out.append(m.group(1))  # "Anamnese. Neuer Absatz." keeps its period
        out.append(typed)
        pos = m.end()
    out.append(text[pos:])
    return _normalize("".join(out))


def _normalize(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(rf" +([{re.escape(_CLOSING)}])", r"\1", text)
    text = re.sub(rf"([{re.escape(_OPENING)}]) +", r"\1", text)
    # a closing mark directly followed by a word needs a space, but not inside numbers like 2,5 or Z. n.
    text = re.sub(r"([,:;?!])(?=[^\W\d])", r"\1 ", text)
    text = re.sub(r"(?<=[a-zäöüß]{2})\.(?=[A-Za-zÄÖÜäöü])", ". ", text)
    text = text.strip(" ")
    return _capitalize_sentences(text)


def _capitalize_sentences(text: str) -> str:
    def cap(m):
        return m.group(0)[:-1] + m.group(0)[-1].upper() if ends_sentence(text[:m.start(2)]) else m.group(0)
    return re.sub(r"([.?!][ ]+|\n)([a-zäöü])", cap, text)


# Phrases Whisper produces from silence or noise; trained on subtitled TV.
_HALLUCINATIONS = re.compile(
    r"^\W*(?:untertitel\b.*|copyright\b.*|vielen dank (?:fürs|für's|für das) (?:zuschauen|zuhören)\W*|"
    r"danke (?:fürs|für's) (?:zuschauen|zuhören)\W*|bis zum nächsten mal\W*|swr \d{4}|"
    r"(?:zdf|ard|wdr|ndr|br|swr)(?:,? \d{4})?\W*)$", re.IGNORECASE)


def is_hallucination(text: str) -> bool:
    t = text.strip()
    return not re.search(r"\w", t) or bool(_HALLUCINATIONS.match(t))


_FILLER = re.compile(r"(?<!\w)(?:ä+h+m*|ö+h+m*|u+h+m*|e+h+m+|h+m+|m+h+m+)(?!\w)", re.IGNORECASE)
# a filler with the commas the recognizer put around it ("Ich, äh, wollte"): drop the marks with it
_FILLER_WITH_MARKS = re.compile(rf",?\s*{_FILLER.pattern}\s*,?", re.IGNORECASE)
# a "sentence" that is only a filler ("... gekommen. Uh."): its period goes too
_FILLER_SENTENCE = re.compile(rf"(?<=[.?!])\s*{_FILLER.pattern}\s*[.?!]", re.IGNORECASE)
# doubles that are real German: "die die Tür", "Sie sie", and digits ("eins eins zwei")
_LEGIT_DOUBLES = {"der", "die", "das", "den", "dem", "des", "sie", "es", "er", "was", "wer", "wie", "ihr", "ihre",
                  "null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn",
                  "elf", "zwölf", "hundert", "tausend", "ha", "na", "so", "gut"}
_DOUBLE = re.compile(r"(?<!\w)(\w+) \1(?!\w)", re.IGNORECASE)


def remove_fillers(text: str) -> str:
    """Drops hesitations (äh, ähm, hm) and stuttered repeats ("ich ich"). Deterministic: never changes a word."""
    text = _FILLER_SENTENCE.sub("", text)
    text = _FILLER_WITH_MARKS.sub(" ", text)
    text = _DOUBLE.sub(lambda m: m.group(0) if m.group(1).lower() in _LEGIT_DOUBLES or m.group(1).isdigit()
                       or m.group(1).lower().endswith(("zig", "ßig", "zehn")) else m.group(1), text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([.?!])", r"\1", text).strip(" ,")
    return text if re.search(r"\w", text) else ""


@dataclass
class Replacements:
    rules: list[tuple[re.Pattern, str]] = field(default_factory=list)

    @classmethod
    def parse(cls, source: str) -> "Replacements":
        rules = []
        for line in source.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=>" not in line:
                continue
            wrong, right = (s.strip() for s in line.split("=>", 1))
            if wrong:
                rules.append((re.compile(rf"(?<!\w){re.escape(wrong)}(?!\w)", re.IGNORECASE), right))
        return cls(rules)

    def apply(self, text: str) -> str:
        for pattern, right in self.rules:
            text = pattern.sub(lambda _: right, text)
        return text


# A pause after these words is a breath, not the end of a sentence. Only words that never end a German
# sentence: separable particles (vor, mit, an, auf, aus, zu ...) do, as in "stellt sich vor".
CONTINUATION_WORDS = {
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines",
    "und", "oder", "aber", "sondern", "dass", "weil", "wenn", "ob", "sowie", "bzw", "sowohl", "weder", "als",
    "wie", "denn", "obwohl", "während", "nachdem", "bevor", "damit",
    "von", "vom", "bei", "beim", "für", "seit", "wegen", "ohne", "zwischen", "gegen", "bis", "im", "am",
    "zum", "zur", "ins", "in", "sehr", "kein", "keine", "keinen", "keinem", "keiner", "etwa", "ca", "eher",
}
PUNCTUATION_MODES = ("auto", "spoken")
_MODEL_MARK = re.compile(r"([,.;:!?])(?=\s|$)")


def strip_model_punctuation(text: str) -> str:
    """Removes the recognizer's own marks, keeping abbreviations (z. B.) and numbers (2,5)."""
    def keep_or_drop(m: re.Match) -> str:
        word = re.search(r"(\w+)$", text[:m.start()])
        if m.group(1) == "." and word and (word.group(1).lower() in ABBREVIATIONS or len(word.group(1)) == 1):
            return m.group(1)
        return ""
    return re.sub(r"[ \t]+", " ", _MODEL_MARK.sub(keep_or_drop, text)).strip()


def _last_word(text: str) -> str:
    words = re.findall(r"\w+", text.lower())
    return words[-1] if words else ""


class Composer:
    """Tracks what was already typed so each new piece gets the right space, casing and punctuation.

    auto: the recognizer punctuates, but a period it puts before a pause is held back until the next
    piece shows whether the sentence goes on. spoken: only dictated punctuation counts (Dragon style).
    """

    def __init__(self, context: str = "", punctuation: str = "auto"):
        if punctuation not in PUNCTUATION_MODES:
            raise ValueError(f"unknown punctuation mode {punctuation!r} ({', '.join(PUNCTUATION_MODES)})")
        self.punctuation = punctuation
        self._text = context
        self._history: list[int] = []
        self._pending = ""

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    def compose(self, raw: str) -> str:
        spoken_end = re.search(r"\bpunkt\W*$", raw, re.IGNORECASE) is not None
        if self.punctuation == "spoken":
            raw = strip_model_punctuation(raw)
        piece = apply_spoken_commands(raw, context=self._text[-200:] + " " if self._text else "")
        if not piece:
            return ""
        lead = ""
        if self._pending:
            if not self._continues(piece):
                lead = self._pending
                self._append_to_last(lead)
            self._pending = ""
        hold = ""
        if self.punctuation == "auto" and piece.endswith(".") and not spoken_end and ends_sentence(piece):
            piece, hold = piece[:-1], "."
        prev = self._text
        if ends_sentence(prev) and piece[0].islower():
            piece = piece[0].upper() + piece[1:]
        if prev and not prev.endswith(("\n", " ")) and piece[0] not in _CLOSING + "\n" and piece[0] != " ":
            piece = " " + piece
        self._text += piece
        self._history.append(len(piece))
        self._pending = hold
        return lead + piece

    def preview(self, raw: str) -> str:
        """What compose(raw) would type, without changing anything."""
        return copy.deepcopy(self).compose(raw)

    def insert(self, text: str) -> str:
        """Inserts text verbatim (snippets): only spacing and the held period are handled."""
        lead = ""
        if self._pending:
            lead = self._pending
            self._append_to_last(lead)
            self._pending = ""
        prev = self._text
        piece = text
        if prev and not prev.endswith(("\n", " ")) and piece[:1] not in tuple(_CLOSING + "\n "):
            piece = " " + piece
        self._text += piece
        self._history.append(len(piece))
        return lead + piece

    def flush(self) -> str:
        """Types a held period once it is clear nothing follows (stop or a longer silence)."""
        if not self._pending:
            return ""
        mark, self._pending = self._pending, ""
        if _last_word(self._text) in CONTINUATION_WORDS:
            return ""
        self._append_to_last(mark)
        return mark

    def _continues(self, piece: str) -> bool:
        first = re.search(r"[^\W\d_]", piece)
        return bool(first and first.group(0).islower()) or _last_word(self._text) in CONTINUATION_WORDS

    def _append_to_last(self, mark: str) -> None:
        self._text += mark
        if self._history:
            self._history[-1] += len(mark)
        else:
            self._history.append(len(mark))

    def undo(self) -> int:
        self._pending = ""
        if not self._history:
            return 0
        n = self._history.pop()
        self._text = self._text[:-n]
        return n

    def tail(self, n: int) -> str:
        return self._text[-n:]

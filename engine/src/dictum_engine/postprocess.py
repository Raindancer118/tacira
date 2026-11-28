"""Turns raw recognizer text into what gets typed: spoken punctuation, replacements, spacing and casing."""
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
    words = re.findall(r"\w+", prefix.lower())[-2:]
    if not words:
        return False
    if words[-1] in DETERMINERS:
        return True
    return len(words) == 2 and words[0] in DETERMINERS and words[1].endswith(("e", "er", "en", "em", "es"))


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


class Composer:
    """Tracks what was already typed so each new piece gets the right space and casing."""

    def __init__(self, context: str = ""):
        self._text = context
        self._history: list[int] = []

    def compose(self, raw: str) -> str:
        prev = self._text
        piece = apply_spoken_commands(raw, context=prev[-200:] + " " if prev else "")
        if not piece:
            return ""
        if ends_sentence(prev) and piece[0].islower():
            piece = piece[0].upper() + piece[1:]
        if prev and not prev.endswith(("\n", " ")) and piece[0] not in _CLOSING + "\n" and piece[0] != " ":
            piece = " " + piece
        self._text += piece
        self._history.append(len(piece))
        return piece

    def undo(self) -> int:
        if not self._history:
            return 0
        n = self._history.pop()
        self._text = self._text[:-n]
        return n

    def tail(self, n: int) -> str:
        return self._text[-n:]

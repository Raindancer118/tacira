"""New (1996/2006) versus old German spelling, limited to the ss/ß change that covers almost all
differences a dictation runs into.

old -> new needs a word list: whether ß follows a short vowel (daß -> dass) or a long one (Fuß stays)
is not visible in the spelling. new -> old is a clean rule: old spelling writes ss only between vowels,
otherwise ß (Fluss -> Fluß, musste -> mußte, but Wasser stays).
"""
import re

SPELLINGS = ("neu", "alt")

# Each pattern matches one old ß that becomes ss. Lookarounds keep long-vowel words (Spaß, groß,
# Muße, müßig, weißt) untouched.
_OLD_SS = [
    r"\bda(ß)\b",
    r"mu(ß)(?=t|\b)",
    r"mü(ß)(?=t\b|te)",
    r"wu(ß)(?=t)",
    r"wü(ß)(?=t)",
    r"(?<![bg])la(ß)(?=t|\b)",
    r"lä(ß)(?=t|\b)",
    r"hä(ß)(?=lich)",
    r"(?<![eaä])i(ß)(?=t\b)",
    r"\bmi(ß)(?=[a-zäöü])",
    r"(?:flu|schlu|ku|bi|proze|stre|ha|ri|schu|genu|fa|kompromi|schlo|gebi|imbi|erla|anla|verla|"
    r"(?<!s)pa|na|bla|gewi|bo|fitne)(ß)(?=[^a-zäöüy]|\b|[bcdfghjklmnpqrstvwxz])",
]
_OLD_SS_RE = [re.compile(p, re.IGNORECASE) for p in _OLD_SS]

_VOWEL = "aeiouäöüAEIOUÄÖÜ"
_NEW_SS_RE = re.compile(rf"(?<=[{_VOWEL}])ss(?![{_VOWEL}yY])")


def to_new(text: str) -> str:
    for rx in _OLD_SS_RE:
        text = rx.sub(lambda m: m.group(0)[:m.start(1) - m.start(0)] + "ss" + m.group(0)[m.end(1) - m.start(0):], text)
    return text


def to_old(text: str) -> str:
    def word(m: re.Match) -> str:
        w = m.group(0)
        if w.isupper():  # acronyms: SS, ISS, CSS
            return w
        return _NEW_SS_RE.sub("ß", w)
    return re.sub(r"\w+", word, text)


def apply(text: str, spelling: str) -> str:
    return to_old(text) if spelling == "alt" else to_new(text)

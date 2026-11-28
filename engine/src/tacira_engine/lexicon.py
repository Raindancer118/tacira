"""Snaps misheard specialist terms to the lexicon by spelling and German phonetics (Kölner Phonetik)."""
import re
from importlib import resources
from pathlib import Path

from rapidfuzz import fuzz, process

MIN_LEN = 6
SUFFIXES = ("", "e", "en", "er", "es", "em", "n", "s", "en")
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_PAIR_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{3,}")


def koelner_phonetik(word: str) -> str:
    w = word.upper().replace("Ä", "A").replace("Ö", "O").replace("Ü", "U").replace("ß", "S")
    w = re.sub(r"[^A-Z]", "", w)
    codes = []
    for i, ch in enumerate(w):
        prev = w[i - 1] if i else ""
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if ch in "AEIJOUY":
            c = "0"
        elif ch == "H":
            c = ""
        elif ch == "B":
            c = "1"
        elif ch == "P":
            c = "3" if nxt == "H" else "1"
        elif ch in "DT":
            c = "8" if nxt in ("C", "S", "Z") and nxt else "2"
        elif ch in "FVW":
            c = "3"
        elif ch in "GKQ":
            c = "4"
        elif ch == "C":
            if i == 0:
                c = "4" if nxt in tuple("AHKLOQRUX") and nxt else "8"
            else:
                c = "4" if nxt in tuple("AHKOQUX") and nxt and prev not in ("S", "Z") else "8"
        elif ch == "X":
            c = "8" if prev in ("C", "K", "Q") and prev else "48"
        elif ch == "L":
            c = "5"
        elif ch in "MN":
            c = "6"
        elif ch == "R":
            c = "7"
        else:  # S, Z
            c = "8"
        codes.append(c)
    out = ""
    for c in "".join(codes):
        if not out or out[-1] != c:
            out += c
    return out[0] + out[1:].replace("0", "") if out else ""


class Lexicon:
    def __init__(self, terms):
        self.terms = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        self._lower = {t.lower(): t for t in self.terms}
        # parts of multi-word terms ("Colitis" in "Colitis ulcerosa") are correct words, never corrected
        self._parts = {w.lower() for t in self.terms if re.search(r"[\s-]", t) for w in re.split(r"[\s-]+", t)}
        self._known = set(self._lower) | self._parts
        self._keys = list(self._lower)
        self._codes = {k: koelner_phonetik(k) for k in self._keys}

    def __len__(self):
        return len(self.terms)

    @classmethod
    def from_file(cls, path: Path) -> "Lexicon":
        if not path.exists():
            return cls([])
        return cls(l for l in path.read_text(encoding="utf-8").splitlines() if not l.startswith("#"))

    @classmethod
    def bundled(cls) -> "Lexicon":
        text = resources.files("tacira_engine.data").joinpath("medizin.txt").read_text(encoding="utf-8")
        return cls(l for l in text.splitlines() if not l.startswith("#"))

    def merged(self, other: "Lexicon") -> "Lexicon":
        return Lexicon(self.terms + other.terms)

    def prompt_terms(self, max_chars: int) -> list[str]:
        out, size = [], 0
        for t in self.terms:
            if size + len(t) + 2 > max_chars:
                break
            out.append(t)
            size += len(t) + 2
        return out

    def correct(self, text: str) -> str:
        if not self._keys:
            return text
        return _WORD.sub(lambda m: self._fix(m.group(0)), self._join_split_terms(text))

    def _join_split_terms(self, text: str) -> str:
        """Recognizers split long terms: "Sinus Rhythmus", "Kulitzus Doliciasis" -> one lexicon term.
        One pass from left to right, so it always ends; terms that are two words themselves
        ("Diabetes mellitus") are never the target of a join."""
        out, pos = [], 0
        words = list(_PAIR_WORD.finditer(text))
        i = 0
        while i < len(words) - 1:
            a, b = words[i], words[i + 1]
            wa, wb = a.group(0).lower(), b.group(0).lower()
            if text[a.end():b.start()] in (" ", "-") and min(len(wa), len(wb)) >= 4:
                joined = wa + wb
                # with a known word involved only an exact compound counts: "Myokard intakt" must never
                # turn into "Myokardinfarkt"
                if joined in self._lower:
                    hit = (self._lower[joined], "")
                elif wa in self._known or wb in self._known:
                    hit = None
                else:
                    hit = self._match(joined)
                if hit and not hit[1] and not re.search(r"[\s-]", hit[0]):
                    out.append(text[pos:a.start()])
                    out.append(_case_like(hit[0], a.group(0)))
                    pos = b.end()
                    i += 2
                    continue
            i += 1
        out.append(text[pos:])
        return "".join(out)

    def _fix(self, word: str) -> str:
        low = word.lower()
        if len(low) < MIN_LEN or low in self._known:
            return word
        hit = self._match(low)
        if not hit:
            return word
        term, suffix = hit
        return _case_like(term, word) + (word[len(word) - len(suffix):] if suffix else "")

    def _match(self, low: str):
        """Best lexicon term for a lowercase word, as (term, inflection suffix), or None."""
        best = None
        for suffix in SUFFIXES:
            if suffix and not low.endswith(suffix):
                continue
            stem = low[:len(low) - len(suffix)] if suffix else low
            if stem in self._lower:
                return None  # already a correct (inflected) form
            code = koelner_phonetik(stem)
            for key, score, _ in process.extract(stem, self._keys, scorer=fuzz.ratio, score_cutoff=50, limit=5):
                sound = fuzz.ratio(code, self._codes[key])
                # sound-alike paths only for long words: short ones are too often ordinary German
                if (score >= 85 or (sound >= 85 and score >= 75 and len(stem) >= 10)
                        or (sound >= 88 and score >= 55 and len(stem) >= 14)):
                    rank = score + sound / 10
                    if not best or rank > best[0]:
                        best = (rank, key, suffix)
        return (self._lower[best[1]], best[2]) if best else None


def _case_like(term: str, word: str) -> str:
    return term[0].upper() + term[1:] if word[:1].isupper() else term

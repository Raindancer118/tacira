"""Snaps misheard specialist terms to the lexicon by spelling and German phonetics (Kölner Phonetik)."""
import os
import re
from functools import lru_cache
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
    """Two tiers. `terms` (curated, a few hundred) are correction targets for any word. `secondary`
    (large, e.g. ICD-10-GM words) protects known words and is a target only for words the recognizers
    were unsure about: with 16,000 targets, ordinary German ("Rückmeldung") would otherwise drift to a
    similar-sounding term ("Rückenbildung")."""

    def __init__(self, terms, secondary=()):
        self.terms = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        self._lower = {t.lower(): t for t in self.terms}
        # parts of multi-word terms ("Colitis" in "Colitis ulcerosa") are correct words, never corrected
        self._parts = {w.lower() for t in self.terms if re.search(r"[\s-]", t) for w in re.split(r"[\s-]+", t)}
        self._keys = list(self._lower)
        self._codes = {k: koelner_phonetik(k) for k in self._keys}
        self.secondary = [t for t in dict.fromkeys(t.strip() for t in secondary if t.strip()) if t.lower() not in self._lower]
        self._sec_lower = {t.lower(): t for t in self.secondary}
        self._sec_keys = list(self._sec_lower)
        self._known = set(self._lower) | self._parts | set(self._sec_lower)

    def __len__(self):
        return len(self.terms) + len(self.secondary)

    @classmethod
    def from_file(cls, path: Path) -> "Lexicon":
        if not path.exists():
            return cls([])
        return cls(l for l in path.read_text(encoding="utf-8").splitlines() if not l.startswith("#"))

    @classmethod
    def bundled(cls) -> "Lexicon":
        """Curated list first (it feeds the Whisper prompt), then the ICD-10-GM words."""
        return _bundled()

    def merged(self, other: "Lexicon") -> "Lexicon":
        return Lexicon(self.terms + other.terms, self.secondary + other.secondary)

    def prompt_terms(self, max_chars: int) -> list[str]:
        out, size = [], 0
        for t in self.terms:
            if size + len(t) + 2 > max_chars:
                break
            out.append(t)
            size += len(t) + 2
        return out

    def correct(self, text: str, uncertain: set[str] | None = None) -> str:
        """uncertain: lowercase words the recognizers disagreed on; only those may become secondary terms."""
        if not self._keys and not self._sec_keys:
            return text
        if self._keys:
            text = self._join_split_terms(text)
        return _WORD.sub(lambda m: self._fix(m.group(0), uncertain or set()), text)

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

    def _fix(self, word: str, uncertain: set[str]) -> str:
        low = word.lower()
        if len(low) < MIN_LEN or low in self._known:
            return word
        hit = self._match(low) if self._keys else None
        if not hit and low in uncertain and self._sec_keys:
            hit = self._match_secondary(low)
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

    def _match_secondary(self, low: str):
        """Strict: near-identical spelling only, and never for short words."""
        if len(low) < 8:
            return None
        for key, _, _ in process.extract(low, self._sec_keys, scorer=fuzz.ratio, score_cutoff=90, limit=3):
            # differing only in the ending is inflection (bestehen/bestehend), not a misheard word
            prefix = len(os.path.commonprefix([low, key]))
            if prefix < min(len(low), len(key)) - 2:
                return self._sec_lower[key], ""
        return None


@lru_cache(maxsize=1)
def _bundled() -> "Lexicon":
    data = resources.files("tacira_engine.data")
    read = lambda name: [l for l in data.joinpath(name).read_text(encoding="utf-8").splitlines() if not l.startswith("#")]
    return Lexicon(read("medizin.txt"), secondary=read("icd10gm_woerter.txt"))


def _case_like(term: str, word: str) -> str:
    return term[0].upper() + term[1:] if word[:1].isupper() else term

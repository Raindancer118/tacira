"""Text snippets ("Textbausteine"): saying "Baustein Knie MRT" inserts the stored text.

File format, readable without docs: each snippet starts with a line "# Name", the text follows.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

TRIGGERS = ("textbaustein", "baustein", "vorlage")


def _norm(name: str) -> str:
    return re.sub(r"[^\w]+", " ", name.lower().replace("ß", "ss")).strip()


@dataclass
class Snippets:
    items: dict[str, str] = field(default_factory=dict)

    @classmethod
    def parse(cls, source: str) -> "Snippets":
        items, name, lines = {}, None, []
        for line in source.splitlines():
            if line.startswith("# "):
                if name:
                    items[name] = "\n".join(lines).strip()
                name, lines = line[2:].strip(), []
            elif name is not None:
                lines.append(line)
        if name:
            items[name] = "\n".join(lines).strip()
        return cls({k: v for k, v in items.items() if k and v})

    @classmethod
    def from_file(cls, path: Path) -> "Snippets":
        return cls.parse(path.read_text(encoding="utf-8")) if path.exists() else cls()

    def names(self) -> list[str]:
        return list(self.items)

    def get(self, name: str) -> str:
        return self.items[name]

    def find(self, spoken: str) -> str | None:
        """Best snippet name for what was said, tolerant to recognizer spelling ("Torax", "Knie-MRT")."""
        if not self.items:
            return None
        keys = {_norm(n): n for n in self.items}
        hit = process.extractOne(_norm(spoken), list(keys), scorer=fuzz.ratio, score_cutoff=80)
        return keys[hit[0]] if hit else None


def spoken_snippet(text: str) -> str | None:
    """'Baustein Knie MRT.' -> 'Knie MRT'; None if the utterance is not a snippet command."""
    words = re.sub(r"[^\w ]", " ", text).split()
    if len(words) >= 2 and words[0].lower() in TRIGGERS:
        return " ".join(words[1:])
    return None

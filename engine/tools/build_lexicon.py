"""Builds data/icd10gm_woerter.txt: single words from the ICD-10-GM alphabetical index (BfArM).

    python tools/build_lexicon.py <icd10gm20XXalpha_edvtxt_*.txt>

Only words are taken, never the classification itself (no codes, no entries), so the BfArM's
"Änderungsverbot" for the work is not touched; the required citation goes into the file header.
"""
import re
import sys
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "tacira_engine" / "data" / "icd10gm_woerter.txt"
MIN_LEN = 6
MIN_COUNT = 2  # once-only words are mostly rare names and typos of compounds

HEADER = """# Fachwörter aus dem Alphabetischen Verzeichnis der ICD-10-GM {version}, einzelne Wörter, keine Kodes.
# Quelle: ICD-10-GM {version}, Alphabetisches Verzeichnis, herausgegeben vom Bundesinstitut für Arzneimittel
# und Medizinprodukte (BfArM) im Auftrag des Bundesministeriums für Gesundheit (BMG), unter Verwendung der
# maschinenlesbaren Fassung des BfArM. Das Alphabetische Verzeichnis entstand auf der Basis des
# Diagnosenthesaurus des Zentralinstituts für die kassenärztliche Versorgung in der Bundesrepublik
# Deutschland (Zi). Erzeugt mit engine/tools/build_lexicon.py.
"""


def words(text: str):
    for w in re.findall(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]*[A-Za-zÄÖÜäöüß]", text):
        if len(w) >= MIN_LEN and not w.isupper():
            yield w


def main():
    src = Path(sys.argv[1])
    version = re.search(r"icd10gm(\d{4})", src.name).group(1)
    forms: dict[str, Counter] = {}
    for line in src.read_text(encoding="utf-8").splitlines():
        text = line.split("|")[-1]
        for w in words(text):
            forms.setdefault(w.lower(), Counter())[w] += 1
    kept = []
    for low, c in forms.items():
        if sum(c.values()) >= MIN_COUNT:
            kept.append((sum(c.values()), c.most_common(1)[0][0]))
    kept.sort(key=lambda x: (-x[0], x[1].lower()))
    OUT.write_text(HEADER.format(version=version) + "\n".join(w for _, w in kept) + "\n", encoding="utf-8")
    print(f"{len(kept)} words -> {OUT}")


if __name__ == "__main__":
    main()

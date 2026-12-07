"""Accuracy and speed of the whole pipeline on recorded dictations.

    uv run --extra bench python -m tacira_engine.bench --recognizer hybrid --samples 3

The Corti med-dictate set may only be used for evaluation (no training, no tuning of word lists from
it). It lives outside the repo under ~/.local/share/tacira/eval/.
"""
import argparse
import io
import json
import re
import time
from collections import Counter
from pathlib import Path

import numpy as np
from rapidfuzz.distance import Levenshtein

from .config import DATA_DIR, Settings

CORTI = DATA_DIR / "eval" / "corti" / "de" / "test-00000-of-00001.parquet"
DEV = DATA_DIR / "eval" / "dev"


def _spell_integers(text: str) -> str:
    # "47" and "siebenundvierzig" are the same dictation; compare both as words (decimals stay digits)
    from num2words import num2words

    return re.sub(r"(?<![\d,])\d+(?![\d,]\d)", lambda m: " " + num2words(int(m.group(0)), lang="de") + " ", text)


def normalize(text: str) -> list[str]:
    text = text.lower().replace("\n", " ")
    text = _spell_integers(text)
    text = re.sub(r"(?<=\d),(?=\d)", "\0", text)       # keep 2,5 together
    text = re.sub(r"[^\w\0]+", " ", text).replace("\0", ",")
    return text.split()


def wer(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    return Levenshtein.distance(ref, hyp) / max(1, len(ref))


def term_recall(terms: list[str], hypothesis: str) -> tuple[int, int, list[str]]:
    hyp = " " + " ".join(normalize(hypothesis)) + " "
    unique = list(dict.fromkeys(terms))
    missed = [t for t in unique if " " + " ".join(normalize(t)) + " " not in hyp]
    return len(unique) - len(missed), len(unique), missed


def format_score(reference: str, hypothesis: str) -> float:
    """How many of the reference's colons, commas, periods and paragraph breaks the output has (F1 of counts)."""
    marks = lambda s: Counter({":": s.count(":"), ",": len(re.findall(r",(?!\d)", s)),
                               ".": len(re.findall(r"\.(?!\d)", s)), "¶": s.count("\n\n")})
    r, h = marks(reference), marks(hypothesis)
    hit = sum((r & h).values())
    if not hit:
        return 0.0
    precision, recall = hit / sum(h.values()), hit / sum(r.values())
    return 2 * precision * recall / (precision + recall)


def load_corti(limit: int | None):
    import pyarrow.parquet as pq
    import soundfile as sf

    rows = pq.read_table(CORTI).to_pylist()
    for row in rows[:limit]:
        audio, sr = sf.read(io.BytesIO(row["audio"]["bytes"]), dtype="float32")
        assert sr == 16000, sr
        yield row["id"], audio, row["transcription_formatted"], row["medical_terms_formatted"]


def load_dev(limit: int | None):
    import wave

    manifest = json.loads((DEV / "manifest.json").read_text(encoding="utf-8"))
    for item in manifest[:limit]:
        with wave.open(str(DEV / item["file"])) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        # natural-speech items are dictated without spoken punctuation
        yield item["file"], audio, item["ref"], item["terms"], {"profile": item["profile"],
                                                                "punctuation": item.get("punctuation", "spoken")}


def load(dataset: str, limit: int | None):
    if dataset == "dev":
        yield from load_dev(limit)
    else:
        for sid, audio, ref, terms in load_corti(limit):
            yield sid, audio, ref, terms, {"profile": "medizin", "punctuation": "spoken"}


def run_dictation(engine, audio: np.ndarray, **start) -> tuple[str, float, list[float]]:
    """Streams audio in 100 ms chunks like the client. Returns text, compute seconds, per-final latencies."""
    session = engine.session()
    session.restart(**start)
    typed, latencies, busy = "", [], 0.0
    for i in range(0, len(audio), 1600):
        t0 = time.monotonic()
        events = session.on_audio(audio[i:i + 1600], partials=False)
        dt = time.monotonic() - t0
        busy += dt
        for ev in events:
            if ev["type"] == "final":
                typed += ev["text"]
                latencies.append(dt)
            elif ev["type"] == "undo":
                typed = typed[:len(typed) - ev["chars"]]
    t0 = time.monotonic()
    for ev in session.stop():
        typed += ev.get("text", "")
    busy += time.monotonic() - t0
    return typed, busy, latencies


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recognizer", default="hybrid")
    ap.add_argument("--samples", type=int, default=None)
    ap.add_argument("--set", choices=["corti", "dev"], default="corti",
                    help="corti: evaluation only (licence); dev: own recordings, fine for tuning")
    ap.add_argument("--speed", choices=["genau", "schnell"], default="genau")
    ap.add_argument("--only", help="only dev items whose id starts with this (e.g. nat)")
    ap.add_argument("--beam", type=int, default=None, help="Whisper beam size for finals")
    ap.add_argument("--model", help="Whisper model directory (CTranslate2) instead of the configured one")
    ap.add_argument("--no-icd", action="store_true", help="without the ICD-10-GM words (for comparison)")
    ap.add_argument("--out", type=Path, help="write per-sample results as JSON")
    a = ap.parse_args()

    from .server import build_engine

    s = Settings.load()
    s.recognizer = a.recognizer
    if a.model:
        s.model = a.model
    s.vocabulary_file = s.replacements_file = s.snippets_file = "/nonexistent"  # measure the product defaults
    engine = build_engine(s)
    if a.no_icd:
        from .lexicon import Lexicon
        engine.lexicon = Lexicon(engine.lexicon.terms)
    if a.beam:
        for r in (engine.transcriber, getattr(engine.transcriber, "final", None)):
            if hasattr(r, "beam_size"):
                r.beam_size = a.beam

    results, total_audio, total_busy = [], 0.0, 0.0
    refs = []
    for sid, audio, ref, terms, start in load(a.set, a.samples):
        if a.only and not sid.startswith(a.only):
            continue
        refs.append(ref)
        text, busy, lat = run_dictation(engine, audio, speed=a.speed, **start)
        hit, n, missed = term_recall(terms, text)
        res = {"id": sid, "seconds": round(len(audio) / 16000, 1), "wer": round(wer(ref, text), 4),
               "terms": f"{hit}/{n}", "format": round(format_score(ref, text), 3),
               "rtf": round(busy / (len(audio) / 16000), 3),
               "final_latency_p50": round(float(np.median(lat)), 2) if lat else None,
               "missed_terms": missed[:15], "text": text}
        results.append(res)
        total_audio += len(audio) / 16000
        total_busy += busy
        print(f"{sid}: WER {res['wer']:.1%}  Fachbegriffe {res['terms']}  Format {res['format']:.2f}  "
              f"RTF {res['rtf']:.2f}  Latenz p50 {res['final_latency_p50']}s", flush=True)

    words = sum(len(normalize(r["text"])) for r in results)
    ref_words = 0
    errors = 0.0
    for r, ref in zip(results, refs):
        n = len(normalize(ref))
        ref_words += n
        errors += r["wer"] * n
    hits = sum(int(r["terms"].split("/")[0]) for r in results)
    total = sum(int(r["terms"].split("/")[1]) for r in results)
    fmt = sum(r["format"] for r in results) / len(results)
    print(f"\n== {a.set} {a.recognizer} {a.speed}{' beam ' + str(a.beam) if a.beam else ''}: Format {fmt:.2f}  "
          f"WER {errors / ref_words:.1%}  Fachbegriffe {hits}/{total} ({hits / total:.1%})  "
          f"RTF {total_busy / total_audio:.2f}  ({total_audio / 60:.1f} min Audio, {words} Wörter)")
    if a.out:
        a.out.write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

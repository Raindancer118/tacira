"""Builds the development set: our own invented dictations, read by several free Piper voices.

Tuning (word lists, heuristics) happens on this set only. The Corti set is evaluation-only by licence.

    python tools/make_devset.py --piper <piper binary> --voices <dir with .onnx voices> --out <dir>
"""
import argparse
import json
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

COMMANDS = r"(Doppelpunkt|Komma|Punkt|Neuer Absatz|Neue Zeile)"
VOICES = [("de_DE-thorsten-high", None), ("de_DE-kerstin-medium", None), ("de_DE-mls-medium", 12),
          ("de_DE-mls-medium", 87), ("de_DE-ramona-low", None), ("de_DE-karlsson-low", None)]


def speakable(spoken: str) -> str:
    # a short breath before and after each command, as people dictate
    return re.sub(rf"\s*\b{COMMANDS}\b\s*", r", \1, ", spoken).strip(", ")


def read_wav16(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        rate = w.getframerate()
    if rate != 16000:
        t = np.arange(0, len(audio) / rate, 1 / 16000)
        audio = np.interp(t, np.arange(len(audio)) / rate, audio).astype(np.float32)
    return audio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--piper", required=True)
    ap.add_argument("--voices", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", help="only texts whose id starts with this; other recordings in the manifest stay")
    a = ap.parse_args()
    texts = json.loads((Path(__file__).parent / "devset_texts.json").read_text(encoding="utf-8"))
    a.out.mkdir(parents=True, exist_ok=True)
    manifest = []
    if a.only:
        texts = [t for t in texts if t["id"].startswith(a.only)]
        old = a.out / "manifest.json"
        if old.exists():
            manifest = [m for m in json.loads(old.read_text(encoding="utf-8")) if not m["id"].startswith(a.only)]
    with tempfile.TemporaryDirectory() as tmp:
        for t in texts:
            for voice, speaker in VOICES:
                raw = Path(tmp) / "raw.wav"
                cmd = [a.piper, "-m", str(a.voices / f"{voice}.onnx"), "-f", str(raw)]
                if speaker is not None:
                    cmd += ["-s", str(speaker)]
                subprocess.run(cmd, input=speakable(t["spoken"]), text=True, check=True, capture_output=True)
                audio = np.concatenate([np.zeros(8000, np.float32), read_wav16(raw), np.zeros(16000, np.float32)])
                name = f"{t['id']}_{voice.split('-')[1]}{'' if speaker is None else speaker}.wav"
                with wave.open(str(a.out / name), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(16000)
                    w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
                manifest.append({"file": name, **{k: t[k] for k in ("id", "profile", "ref", "terms", "punctuation") if k in t}})
    (a.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(manifest)} recordings in {a.out}")


if __name__ == "__main__":
    main()

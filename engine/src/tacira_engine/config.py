"""Settings from ~/.config/tacira/config.toml; every key is optional."""
import os
import sys
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

if sys.platform == "win32":
    _BASE = Path(os.environ.get("APPDATA", Path.home())) / "tacira"
    CONFIG_DIR = Path(os.environ.get("TACIRA_CONFIG_DIR", _BASE))
    DATA_DIR = Path(os.environ.get("TACIRA_DATA_DIR", _BASE))
else:
    CONFIG_DIR = Path(os.environ.get("TACIRA_CONFIG_DIR", Path.home() / ".config" / "tacira"))
    DATA_DIR = Path(os.environ.get("TACIRA_DATA_DIR", Path.home() / ".local" / "share" / "tacira"))


@dataclass
class Settings:
    recognizer: str = "auto"  # auto | hybrid | whisper | parakeet | canary
    model: str = str(DATA_DIR / "models" / "large-v3-turbo")
    parakeet_model: str = ""  # directory; empty = shipped with the installer, else downloaded once to the data dir
    device: str = "auto"
    compute_type: str = "int8_float16"
    language: str = "de"
    host: str = "127.0.0.1"
    port: int = 47615
    vocabulary_file: str = str(CONFIG_DIR / "vocabulary.txt")
    replacements_file: str = str(CONFIG_DIR / "replacements.txt")
    snippets_file: str = str(CONFIG_DIR / "bausteine.txt")
    end_silence_ms: int = 700

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or CONFIG_DIR / "config.toml"
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"unknown settings in {path}: {', '.join(sorted(unknown))}")
        return cls(**data)


def parakeet_dir(settings: Settings) -> Path:
    """Where the Parakeet model lives. A directory that does not exist yet gets the download."""
    if settings.parakeet_model:
        return Path(settings.parakeet_model)
    if getattr(sys, "frozen", False):
        # installer layout: <app>/engine/tacira-engine.exe and <app>/models/parakeet
        bundled = Path(sys.executable).parent.parent / "models" / "parakeet"
        if (bundled / "config.json").exists():
            return bundled
    return DATA_DIR / "models" / "parakeet"

"""Settings from ~/.config/tacira/config.toml; every key is optional."""
import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("TACIRA_CONFIG_DIR", Path.home() / ".config" / "tacira"))
DATA_DIR = Path(os.environ.get("TACIRA_DATA_DIR", Path.home() / ".local" / "share" / "tacira"))


@dataclass
class Settings:
    recognizer: str = "auto"  # auto | hybrid | whisper | parakeet | canary
    model: str = str(DATA_DIR / "models" / "large-v3-turbo")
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

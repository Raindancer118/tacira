import sys

from tacira_engine import config
from tacira_engine.config import Settings, parakeet_dir


def make_model(d):
    d.mkdir(parents=True)
    (d / "config.json").write_text("{}")
    return d


def test_configured_parakeet_dir_wins(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    make_model(tmp_path / "data" / "models" / "parakeet")
    assert parakeet_dir(Settings(parakeet_model=str(tmp_path / "eigen"))) == tmp_path / "eigen"


def test_installer_model_next_to_frozen_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "engine" / "tacira-engine.exe"))
    bundled = make_model(tmp_path / "app" / "models" / "parakeet")
    assert parakeet_dir(Settings()) == bundled


def test_falls_back_to_data_dir_where_it_gets_downloaded_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert parakeet_dir(Settings()) == tmp_path / "data" / "models" / "parakeet"


def test_frozen_engine_without_bundled_model_uses_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "engine" / "tacira-engine.exe"))
    assert parakeet_dir(Settings()) == tmp_path / "data" / "models" / "parakeet"

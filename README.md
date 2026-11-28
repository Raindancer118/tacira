# Tacira

Live-Diktat für Arztpraxen, läuft vollständig lokal. Sprache geht nie ins Netz. (Arbeitstitel war „dictum“; Code und Pakete heißen intern noch so.)

- `engine/` – Spracherkennung (Python): Pausen-Erkennung, Whisper/Parakeet, Fachwort-Korrektur, Sprachbefehle. Lokaler WebSocket-Dienst.
- `client/` – Desktop-App (Tauri): Mikrofon, Diktatfenster, Texteingabe in jedes Programm.

## Engine starten

```
cd engine
uv sync --extra cuda      # ohne NVIDIA-GPU: uv sync
uv run dictum-engine
```

Whisper-Modell nach `~/.local/share/dictum/models/large-v3-turbo` (CTranslate2-Format, z. B. `mobiuslabsgmbh/faster-whisper-large-v3-turbo`). Parakeet lädt beim ersten Start automatisch.

Einstellungen (alle optional) in `~/.config/dictum/config.toml`:

```toml
recognizer = "auto"   # auto | hybrid | whisper | parakeet
port = 47615
end_silence_ms = 700
```

Eigene Fachbegriffe: `~/.config/dictum/vocabulary.txt` (ein Begriff pro Zeile). Feste Ersetzungen: `~/.config/dictum/replacements.txt` (`falsch => richtig`).

## Sprachbefehle

Punkt, Komma, Doppelpunkt, Semikolon, Fragezeichen, Ausrufezeichen, Bindestrich, Schrägstrich, Klammer auf/zu, Anführungszeichen auf/zu, neue Zeile, neuer Absatz, „streich das“ (letzte Eingabe löschen), „Mikrofon aus“.

## Tests

```
cd engine && uv run pytest              # mit echtem Modell, falls installiert
DICTUM_SKIP_MODEL=1 uv run pytest       # nur schnelle Tests
```

© 2026 Tom Stieh. Alle Rechte vorbehalten.

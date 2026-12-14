# Tacira

Live-Diktat für Arztpraxen, läuft vollständig lokal. Sprache geht nie ins Netz.

- `engine/` – Spracherkennung (Python): Pausen-Erkennung, Whisper/Parakeet, Fachwort-Korrektur, Sprachbefehle. Lokaler WebSocket-Dienst.
- `client/` – Desktop-App (Rust + Slint, natives Fenster ohne Webview): Mikrofon, Diktatfenster, Texteingabe in jedes Programm.

## Windows installieren

`Tacira-Setup-<version>.exe` von der [Releases-Seite](https://github.com/Raindancer118/tacira/releases) laden und ausführen. Braucht keine Adminrechte, Spracherkennung und Modell (~700 MB) sind dabei, danach läuft alles offline. Ohne NVIDIA-GPU erkennt Parakeet allein (etwas ungenauer als Whisper + Parakeet). Diktate und Einstellungen liegen in `%APPDATA%\tacira` und bleiben beim Deinstallieren erhalten. Mikrofon an/aus: Strg+Alt+D.

## Client starten (Entwicklung)

```
cd client
cargo run --release
```

Startet die Engine bei Bedarf selbst. Mikrofon an/aus: Knopf im Fenster, Strg+Alt+D (Windows/X11) oder `tacira --toggle` (unter Wayland im Compositor als Tastenkürzel binden). Klick auf die Wortmarke zeigt Version und Lizenzhinweise.

## Engine starten

```
cd engine
uv sync --extra cuda      # ohne NVIDIA-GPU: uv sync
uv run tacira-engine
```

Whisper-Modell nach `~/.local/share/tacira/models/large-v3-turbo` (CTranslate2-Format, z. B. `mobiuslabsgmbh/faster-whisper-large-v3-turbo`). Parakeet lädt beim ersten Start automatisch.

Einstellungen (alle optional) in `~/.config/tacira/config.toml`:

```toml
recognizer = "auto"   # auto | hybrid | whisper | parakeet
port = 47615
end_silence_ms = 700
```

Eigene Fachbegriffe: `~/.config/tacira/vocabulary.txt` (ein Begriff pro Zeile). Feste Ersetzungen: `~/.config/tacira/replacements.txt` (`falsch => richtig`).

## Sprachbefehle

Punkt, Komma, Doppelpunkt, Semikolon, Fragezeichen, Ausrufezeichen, Bindestrich, Schrägstrich, Klammer auf/zu, Anführungszeichen auf/zu, neue Zeile, neuer Absatz, „streich das“ (letzte Eingabe löschen), „Mikrofon aus“.

## Tests

```
cd client && cargo test                      # schnell
cd client && TACIRA_E2E=1 cargo test         # inkl. Durchlauf gegen die echte Engine
./client/target/debug/tacira --smoke-test    # Starttest
```

Engine:

```
cd engine && uv run pytest              # mit echtem Modell, falls installiert
TACIRA_SKIP_MODEL=1 uv run pytest       # nur schnelle Tests
```

## Quellen

Fachwortschatz zum Teil aus der ICD-10-GM, Alphabetisches Verzeichnis, herausgegeben vom Bundesinstitut für Arzneimittel und Medizinprodukte (BfArM) im Auftrag des Bundesministeriums für Gesundheit (BMG), unter Verwendung der maschinenlesbaren Fassung des BfArM. Das Alphabetische Verzeichnis entstand auf der Basis des Diagnosenthesaurus des Zentralinstituts für die kassenärztliche Versorgung in der Bundesrepublik Deutschland (Zi). Übernommen werden nur einzelne Wörter (`engine/tools/build_lexicon.py`), nicht die Klassifikation.

## Lizenz

© 2026 Tom Stieh. [PolyForm Noncommercial 1.0.0](LICENSE.md): Nutzen, Ändern und Weitergeben sind für nichtkommerzielle Zwecke frei. Der Einsatz in einer Praxis oder Firma braucht eine eigene Lizenz, bitte melden. Fremde Bestandteile: [THIRD-PARTY.md](THIRD-PARTY.md).

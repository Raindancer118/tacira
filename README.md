<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/marke/tacira-wortmarke-dunkel.svg">
    <img src="docs/marke/tacira-wortmarke-hell.svg" alt="tacira" width="280">
  </picture>
</p>

<p align="center">
  <strong>Live-Diktat für Arztpraxen, das den Praxisrechner nie verlässt.</strong><br>
  Sprechen, und der Text steht im Arztbrief, in der Praxissoftware oder in jedem anderen Programm.
</p>

<p align="center">
  <a href="https://github.com/Raindancer118/tacira/releases/latest"><img alt="Neueste Version" src="https://img.shields.io/github/v/release/Raindancer118/tacira?label=Version&color=4fb3a6&style=flat-square"></a>
  <a href="https://github.com/Raindancer118/tacira/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/Raindancer118/tacira/ci.yml?branch=master&label=Tests&style=flat-square"></a>
  <img alt="Windows und Linux" src="https://img.shields.io/badge/Windows%20%C2%B7%20Linux-121417?style=flat-square">
  <a href="LICENSE.md"><img alt="Lizenz" src="https://img.shields.io/badge/Lizenz-PolyForm%20Noncommercial-121417?style=flat-square"></a>
</p>

<p align="center">
  <a href="https://github.com/Raindancer118/tacira/releases/latest"><b>Für Windows herunterladen</b></a>
  &nbsp;·&nbsp;
  <a href="#umstieg-von-dragon">Umstieg von Dragon</a>
  &nbsp;·&nbsp;
  <a href="#sprachbefehle">Sprachbefehle</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/app-dunkel.png">
  <img src="docs/readme/app-hell.png" alt="Tacira: Liste der Diktate des Tages und ein fertiger Befund">
</picture>

<br>

> Benannt nach Tacita, der römischen Göttin des Schweigens. Was in der Praxis gesagt wird, bleibt dort.

Tacira hört zu, wandelt Sprache auf dem eigenen Rechner in Text und tippt ihn dorthin, wo der Cursor steht. Kein Konto, kein Server und kein Abo. Die Audiodaten verlassen das Gerät zu keinem Zeitpunkt, auch nicht „anonymisiert“ oder „zur Verbesserung des Dienstes“.

## Was es kann

<table>
<tr>
<td width="50%" valign="top">

**Komplett lokal**<br>
Spracherkennung, Fachwort-Korrektur und Verlauf laufen auf dem Praxisrechner. Nach der Installation funktioniert alles ohne Internet.

**Für die Medizin gebaut**<br>
Ein Fachwortschatz aus rund 17 000 Begriffen, großteils aus der ICD-10-GM, zieht „Kolezostoliciasis“ zurück zu *Cholezystolithiasis*, ohne aus „Myokard intakt“ einen Infarkt zu machen. Mit NVIDIA-Grafikkarte arbeiten zwei Erkenner gegeneinander, und was einer überhört, ergänzt der andere.

**Tippt in jedes Programm**<br>
Praxissoftware, Word, Browser oder KIS: Tacira schreibt über eine virtuelle Tastatur und braucht keine Schnittstelle. Wer lieber erst diktiert und dann kopiert, nimmt den eingebauten Editor.

</td>
<td width="50%" valign="top">

**Sprachbefehle und Textbausteine**<br>
„Komma“, „neuer Absatz“, „streich das“. „Baustein Normalbefund Lunge“ setzt den hinterlegten Text ein.

**Genau oder schnell**<br>
*Genau* für Befunde, bei denen eine falsch verstandene Dosis zählt. *Schnell* für Briefe und alles andere, mit Text nach rund einer halben Sekunde. Füllwörter wie „äh“ fliegen raus.

**Umstieg ohne Neuanfang**<br>
Die eigene Wortliste aus Dragon lässt sich mit einem Klick übernehmen, samt gesprochener Formen.

</td>
</tr>
</table>

## Die Diktier-Pille

Beim Diktieren in andere Programme bleibt Tacira klein: eine Kapsel am unteren Bildschirmrand mit der echten Pegelkurve des Mikrofons. Schon Erkanntes steht schwarz, was noch nicht feststeht, grau. *Abbrechen* nimmt alles zurück, was dieses Diktat getippt hat.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/pille-dunkel.png">
    <img src="docs/readme/pille-hell.png" alt="Diktier-Pille mit laufendem Text" width="580">
  </picture>
</p>

Mikrofon an und aus: Knopf im Fenster oder <kbd>Strg</kbd>+<kbd>Alt</kbd>+<kbd>D</kbd>, abbrechen mit <kbd>Esc</kbd>.

## Installation

### Windows 10 und 11

1. [`Tacira-Setup-<version>.exe`](https://github.com/Raindancer118/tacira/releases/latest) herunterladen.
2. Ausführen. Adminrechte sind nicht nötig, die Spracherkennung samt Modell (~700 MB) ist enthalten.
3. Fertig. Tacira startet und ist nach wenigen Sekunden bereit.

Diktate und Einstellungen liegen in `%APPDATA%\tacira` und bleiben beim Deinstallieren erhalten. Unter Windows erkennt Tacira auf dem Prozessor. Eine Grafikkarte ist nicht nötig.

### Linux

Der Client läuft unter X11 und Wayland (getestet mit Hyprland). Die Engine kommt aus diesem Repo, siehe [Entwicklung](#entwicklung). Mit NVIDIA-GPU arbeitet zusätzlich Whisper large-v3-turbo und schreibt die genaueren Endfassungen. Unter Wayland erlaubt der Compositor keine globalen Tastenkürzel: `tacira --toggle` dort als Kürzel binden.

## Sprachbefehle

| Sagen | Ergebnis |
| --- | --- |
| Punkt · Komma · Doppelpunkt · Semikolon | `.` `,` `:` `;` |
| Fragezeichen · Ausrufezeichen | `?` `!` |
| Bindestrich · Gedankenstrich · Schrägstrich | `-` `–` `/` |
| Klammer auf / zu · Anführungszeichen auf / zu | `(` `)` `„` `“` |
| neue Zeile · neuer Absatz | Zeilenumbruch, Leerzeile |
| streich das · rückgängig | nimmt die letzte Äußerung zurück |
| Baustein *Name* | fügt den Textbaustein *Name* ein |
| Mikrofon aus · Diktat beenden | beendet das Diktat |

„Der wichtigste Punkt“ bleibt ein Wort: Steht ein Artikel davor, ist es kein Befehl. Wer Satzzeichen lieber gar nicht spricht, stellt die Zeichensetzung auf *automatisch*. Dann setzt Tacira Punkt und Komma selbst und hält den Punkt vor einer Atempause zurück, bis klar ist, ob der Satz weitergeht.

## Umstieg von Dragon

Dragon speichert keine diktierten Texte, wohl aber die eigene Wortliste. So kommt sie herüber:

1. In Dragon: **Extras → Vokabular-Center → Liste benutzerdefinierter Wörter exportieren**, Dateityp **TXT**.
2. In Tacira: **Wortschatz → Aus Dragon …** und die Datei wählen.
3. Prüfen und **Speichern**.

Begriffe landen in den Fachbegriffen. Gesprochene Formen wie `MB\\em be` werden zu Ersetzungen, damit „em be“ weiter als *MB* ankommt. Schon Vorhandenes überspringt Tacira. Die Datei darf UTF-16, UTF-8 oder Windows-1252 sein, je nachdem, welche Dragon-Version sie geschrieben hat.

## Datenschutz

- **Audio** wird nur im Arbeitsspeicher verarbeitet und nie gespeichert oder übertragen.
- **Verlauf** der Diktate liegt lokal und wird nach einer wählbaren Frist gelöscht (1, 7, 30 oder 90 Tage, Standard 7).
- **Netzwerk**: Tacira spricht nur mit sich selbst über `127.0.0.1`. Es gibt keine Telemetrie und keine Updateprüfung. Einzige Ausnahme ist die Linux-Entwicklerfassung, die das Sprachmodell einmalig von Hugging Face lädt. Im Windows-Installer ist es enthalten.

Tacira ist eine Diktiersoftware und kein Medizinprodukt. Es fasst nichts zusammen und interpretiert nichts. Diktierte Texte gehören wie bei jeder Spracherkennung vor der Freigabe gelesen.

## Unter der Haube

```mermaid
flowchart LR
    mic([Mikrofon]) --> client
    subgraph client [Tacira · Rust + Slint]
        direction TB
        ui[Fenster und Pille]
        kb[virtuelle Tastatur]
    end
    client <-- "WebSocket · 127.0.0.1:47615<br>16 kHz PCM hin, Text zurück" --> engine
    subgraph engine [Engine · Python]
        direction TB
        vad[Silero VAD<br>Äußerungen schneiden] --> asr[Parakeet TDT 0.6B v3<br>+ Whisper large-v3-turbo mit GPU]
        asr --> lex[Fachwort-Korrektur<br>Kölner Phonetik + ICD-10-GM]
        lex --> post[Sprachbefehle, Zeichensetzung,<br>Bausteine, Füllwörter]
    end
    client --> app([Praxissoftware, Word, …])
```

- **Client** (`client/`): natives Fenster in Rust mit [Slint](https://slint.dev), kein Webview. Nimmt das Mikrofon auf, zeigt die Pille und tippt den Text.
- **Engine** (`engine/`): Python-Dienst auf `localhost`. Parakeet liefert die Live-Vorschau und mit NVIDIA-GPU den Abgleich gegen Whisper, das Lücken füllt und Uneinigkeiten markiert. Unter Windows ist sie per PyInstaller in den Installer gepackt.
- **Installer** (`packaging/`): Inno Setup. Jeder Build wird auf einer Windows-Maschine installiert, gestartet, diktiert und wieder deinstalliert. Zusätzlich prüft er, dass jede benötigte DLL mitkommt, denn auf Praxis-PCs fehlt oft die VC++-Laufzeit.

## Entwicklung

```sh
# Engine (Python 3.12, uv)
cd engine
uv sync --extra cuda            # ohne NVIDIA-GPU: uv sync
uv run tacira-engine

# Client (Rust); startet die Engine aus engine/.venv selbst
cd client
cargo run --release
```

Das Parakeet-Modell lädt beim ersten Start nach `~/.local/share/tacira/models/parakeet`. Für Whisper das CTranslate2-Modell `mobiuslabsgmbh/faster-whisper-large-v3-turbo` nach `~/.local/share/tacira/models/large-v3-turbo` legen.

<details>
<summary>Einstellungen der Engine</summary>

`~/.config/tacira/config.toml` (unter Windows `%APPDATA%\tacira\config.toml`), alles optional:

```toml
recognizer = "auto"     # auto | hybrid | whisper | parakeet | canary
port = 47615
end_silence_ms = 700
parakeet_model = ""     # eigener Modellordner
```

Daneben `vocabulary.txt` (ein Begriff pro Zeile), `replacements.txt` (`falsch => richtig`) und `bausteine.txt`. Die App pflegt alle drei über ihre Oberfläche.

</details>

<details>
<summary>Tests</summary>

```sh
cd engine && uv run pytest                   # mit echten Modellen, falls vorhanden
cd engine && TACIRA_SKIP_MODEL=1 uv run pytest
cd client && cargo test
cd client && TACIRA_E2E=1 cargo test         # Diktat einer Testaufnahme durch die echte Engine
client/target/debug/tacira --smoke-test      # Starttest
client/target/debug/tacira --screenshots dir # alle Seiten in beiden Themes als PNG
```

Releases entstehen per Tag (`git tag 0.3.0 && git push origin 0.3.0`). Die CI baut dann Installer und Linux-Binary und veröffentlicht beides.

</details>

## Quellen

Fachwortschatz zum Teil aus der ICD-10-GM, Alphabetisches Verzeichnis, herausgegeben vom Bundesinstitut für Arzneimittel und Medizinprodukte (BfArM) im Auftrag des Bundesministeriums für Gesundheit (BMG), unter Verwendung der maschinenlesbaren Fassung des BfArM. Das Alphabetische Verzeichnis entstand auf der Basis des Diagnosenthesaurus des Zentralinstituts für die kassenärztliche Versorgung in der Bundesrepublik Deutschland (Zi). Übernommen werden nur einzelne Wörter (`engine/tools/build_lexicon.py`), nicht die Klassifikation. Alle weiteren fremden Bestandteile: [THIRD-PARTY.md](THIRD-PARTY.md).

## Lizenz

© 2026 Tom Stieh. Veröffentlicht unter der [PolyForm Noncommercial License 1.0.0](LICENSE.md): Lesen, Ausprobieren, Ändern und Weitergeben sind für nichtkommerzielle Zwecke frei. Für den Einsatz in einer Praxis, Klinik oder Firma gibt es eine eigene Lizenz, dafür bitte ein [Issue](https://github.com/Raindancer118/tacira/issues) aufmachen.

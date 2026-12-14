# Fremde Bestandteile

Tacira selbst steht unter der PolyForm Noncommercial License 1.0.0 (`LICENSE.md`). Mitgeliefert bzw. eingebaut sind:

## Modelle und Daten

- **Parakeet TDT 0.6B v3** (NVIDIA), ONNX-Fassung von istupakov/parakeet-tdt-0.6b-v3-onnx. Lizenz CC BY 4.0, <https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3>. Im Installer unverändert enthalten (int8-Quantisierung von istupakov).
- **Silero VAD** (über faster-whisper), MIT.
- **Whisper large-v3-turbo** (OpenAI, CTranslate2-Fassung von mobiuslabsgmbh), MIT. Nicht im Installer, nur bei NVIDIA-GPU optional.
- Fachwortschatz zum Teil aus der **ICD-10-GM, Alphabetisches Verzeichnis** (BfArM im Auftrag des BMG, auf Basis des Diagnosenthesaurus des Zi). Übernommen werden nur einzelne Wörter, nicht die Klassifikation.

## Client (Rust)

- **Slint** unter der Slint Royalty-free Desktop, Mobile, and Web Applications License 2.0 (Hinweis „About Slint“ in der App).
- Lucide-Icons (ISC), Plus Jakarta Sans (SIL OFL 1.1).
- Rust-Crates unter MIT bzw. Apache-2.0 (cpal, tokio, tungstenite, enigo, arboard, global-hotkey, serde, toml u. a.). Vollständige Liste: `cargo tree` in `client/`.

## Engine (Python, mit PyInstaller gebündelt)

- Python (PSF License), numpy (BSD), RapidFuzz (MIT), websockets (BSD), faster-whisper (MIT), CTranslate2 (MIT), ONNX Runtime (MIT), onnx-asr (MIT), huggingface_hub und tokenizers (Apache-2.0), protobuf (BSD), tqdm (MPL-2.0/MIT).
- **PyAV** (BSD) mit **FFmpeg**-Bibliotheken unter LGPL 2.1. Sie liegen als eigene DLLs im Ordner `engine/` und lassen sich austauschen. Quellcode: <https://ffmpeg.org>.
- PyInstaller-Bootloader (GPL 2 mit Ausnahme für gebündelte Programme).

# PyInstaller spec for the engine as a folder app (onedir starts fast and is one process, so the
# client can stop it). Build from engine/: uv run --group package pyinstaller ../packaging/tacira-engine.spec
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

datas = (
    collect_data_files("faster_whisper")  # Silero VAD model
    + collect_data_files("onnx_asr")  # feature extractors (nemo128.onnx)
    + collect_data_files("tacira_engine")  # word lists
    + copy_metadata("tacira-engine")  # version shown in the app
    + copy_metadata("onnx-asr")  # reads its own version on import
)
binaries = collect_dynamic_libs("ctranslate2") + collect_dynamic_libs("onnxruntime")

a = Analysis(
    [SPECPATH + "/engine_entry.py"],
    binaries=binaries,
    datas=datas,
    hiddenimports=["tacira_engine.recognizers", "tacira_engine.vad", "tacira_engine.transcriber"],
    excludes=["tkinter", "matplotlib", "pyarrow", "num2words", "soundfile", "pytest", "torch"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="tacira-engine", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="tacira-engine", upx=False)

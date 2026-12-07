"""Local WebSocket server. Binary frames are 16 kHz mono int16 PCM; text frames are JSON control messages.

client -> engine: {"type": "start", "context": "...", "profile": "medizin|allgemein", "punctuation": "auto|spoken",
                   "spelling": "neu|alt", "speed": "genau|schnell"}
                  | {"type": "reload"} (vocabulary, replacements and snippets from disk) | {"type": "stop"} | {"type": "ping"} | <pcm bytes>
engine -> client: ready | speech | partial | provisional | final | undo | command | discard | stopped | reloaded
                  | pong | error
                  provisional: quick text for the utterance, replaced by the next final ("" = take it back)
"""
import argparse
import asyncio
import json
import logging
import threading
from importlib.metadata import version
from pathlib import Path

import websockets

from .config import Settings
from .lexicon import Lexicon
from .postprocess import Replacements
from .segmenter import SegmenterConfig
from .session import Session
from .snippets import Snippets

log = logging.getLogger("tacira")


class Engine:
    """Shared models; one Session per connection. Each recognizer serializes its own calls."""

    def __init__(self, transcriber, vad_factory, replacements=None, lexicon=None, segmenter_config=None,
                 user_lexicon=None, snippets=None, loader=None):
        """loader: callable returning (lexicon, user_lexicon, replacements, snippets) from disk, for reload."""
        self.transcriber, self.vad_factory = transcriber, vad_factory
        self.replacements, self.lexicon, self.user_lexicon = replacements, lexicon, user_lexicon
        self.snippets, self.loader = snippets, loader
        self.segmenter_config = segmenter_config
        self.lock = threading.Lock()

    def session(self) -> Session:
        return Session(self.transcriber, self.vad_factory(), self.replacements,
                       self.segmenter_config, self.lexicon, self.user_lexicon, self.snippets)

    def reload(self) -> None:
        if self.loader:
            self.lexicon, self.user_lexicon, self.replacements, self.snippets = self.loader()


async def handle(engine: Engine, ws):
    session = engine.session()
    inbox: asyncio.Queue = asyncio.Queue()    # audio and control, in arrival order
    finals: asyncio.Queue = asyncio.Queue()   # finished utterances; slow recognition happens here

    async def send(events):
        for ev in events:
            if ev["type"] != "discard":
                await ws.send(json.dumps(ev, ensure_ascii=False))

    async def route(events):
        """Live events go out at once, utterances queue up for the finals worker."""
        for ev in events:
            if ev["type"].startswith("_"):
                await finals.put(ev)
            elif ev["type"] != "discard":
                await ws.send(json.dumps(ev, ensure_ascii=False))

    async def finals_worker():
        while True:
            item = await finals.get()
            try:
                if item is None:
                    return
                kind = item["type"]
                if kind == "_utterance":
                    loop = asyncio.get_running_loop()
                    sent = []

                    def provisional(ev):  # called from a worker thread while Whisper still runs
                        sent.append(asyncio.run_coroutine_threadsafe(ws.send(json.dumps(ev, ensure_ascii=False)), loop))

                    events = await asyncio.to_thread(session.finalize, item["audio"], provisional)
                    for f in sent:
                        await asyncio.wrap_future(f)  # provisional text strictly before the final one
                    await send(events)
                elif kind == "_flush":
                    await send(await asyncio.to_thread(session.flush_pending))
                elif kind == "_stopped":
                    await ws.send(json.dumps({"type": "stopped"}))
                elif kind == "_call":
                    await item["fn"]()
            finally:
                finals.task_done()

    async def worker():
        while True:
            msg = await inbox.get()
            if msg is None:
                return
            kind, payload = msg
            if kind == "audio":
                # under backlog the preview is pointless; utterances still go through in order
                partials = inbox.qsize() == 0
                await route(await asyncio.to_thread(session.on_audio, payload, partials, True))
            elif kind == "start":
                await finals.join()  # the previous dictation finishes typing first
                try:
                    session.restart(**payload)
                except ValueError as e:
                    await ws.send(json.dumps({"type": "error", "message": str(e)}))
            elif kind == "stop":
                await route(session.stop_audio())
                await finals.put({"type": "_stopped"})
            elif kind == "reload":
                async def reload():
                    await asyncio.to_thread(engine.reload)
                    session.update(engine.lexicon, engine.user_lexicon, engine.replacements, engine.snippets)
                    await ws.send(json.dumps({"type": "reloaded"}))
                await finals.put({"type": "_call", "fn": reload})

    finals_task = asyncio.create_task(finals_worker())
    task = asyncio.create_task(worker())
    await ws.send(json.dumps({"type": "ready", "version": version("tacira-engine")}))
    try:
        async for raw in ws:
            if isinstance(raw, bytes):
                await inbox.put(("audio", Session.pcm_to_float(raw)))
                continue
            try:
                msg = json.loads(raw)
                kind = msg["type"]
            except (ValueError, KeyError, TypeError) as e:
                await ws.send(json.dumps({"type": "error", "message": f"bad message: {e}"}))
                continue
            if kind == "start":
                await inbox.put(("start", {
                    "context": str(msg.get("context", "")),
                    "profile": str(msg.get("profile", "medizin")),
                    "punctuation": str(msg.get("punctuation", "auto")),
                    "spelling": str(msg.get("spelling", "neu")),
                    "speed": str(msg.get("speed", "genau")),
                }))
            elif kind == "stop":
                await inbox.put(("stop", None))
            elif kind == "reload":
                await inbox.put(("reload", None))
            elif kind == "ping":
                await ws.send(json.dumps({"type": "pong"}))
            else:
                await ws.send(json.dumps({"type": "error", "message": f"unknown type {kind!r}"}))
    except websockets.ConnectionClosed:
        pass
    finally:
        await inbox.put(None)
        await task
        await finals.put(None)
        await finals_task


async def serve(engine: Engine, host: str, port: int):
    return await websockets.serve(lambda ws: handle(engine, ws), host, port, max_size=2 ** 22)


def build_engine(settings: Settings) -> Engine:
    from . import recognizers
    from .vad import SileroFrameVad

    def load():
        user_lexicon = Lexicon.from_file(Path(settings.vocabulary_file))
        replacements = Replacements.parse(Path(settings.replacements_file).read_text(encoding="utf-8")) \
            if Path(settings.replacements_file).exists() else Replacements()
        snippets = Snippets.from_file(Path(settings.snippets_file))
        return Lexicon.bundled().merged(user_lexicon), user_lexicon, replacements, snippets

    lexicon, user_lexicon, replacements, snippets = load()
    transcriber = recognizers.build(settings)
    return Engine(transcriber, SileroFrameVad, replacements, lexicon,
                  SegmenterConfig(end_silence_ms=settings.end_silence_ms), user_lexicon, snippets, load)


def main() -> None:
    ap = argparse.ArgumentParser(prog="tacira-engine", description="Local speech recognition for live dictation.")
    ap.add_argument("--config", type=Path, help="config.toml (default ~/.config/tacira/config.toml)")
    ap.add_argument("--port", type=int)
    ap.add_argument("--recognizer", choices=["auto", "hybrid", "whisper", "parakeet", "canary"])
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.load(a.config)
    if a.port:
        settings.port = a.port
    if a.recognizer:
        settings.recognizer = a.recognizer

    async def run():
        engine = await asyncio.to_thread(build_engine, settings)
        server = await serve(engine, settings.host, settings.port)
        log.info("listening on ws://%s:%d", settings.host, settings.port)
        await server.wait_closed()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass

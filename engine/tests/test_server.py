import asyncio
import json

import numpy as np
import websockets

from tacira_engine.server import Engine, serve
from tests.test_segmenter import fake_vad, frames
from tests.test_session import ScriptedTranscriber


def pcm(audio: np.ndarray) -> bytes:
    return (audio * 32767).astype("<i2").tobytes()


async def collect(ws, until, timeout=5.0):
    out = []
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
        out.append(msg)
        if msg["type"] == until:
            return out


def run_server_test(test):
    async def main():
        engine = Engine(ScriptedTranscriber(["Der Patient kommt Punkt", "Zweiter Satz"]), lambda: fake_vad)
        server = await serve(engine, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                await test(ws)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(main())


def test_handshake_reports_ready():
    async def t(ws):
        hello = json.loads(await ws.recv())
        assert hello["type"] == "ready"
        assert hello["version"]
    run_server_test(t)


def test_audio_round_trip():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "start", "context": ""}))
        await ws.send(pcm(np.concatenate([frames(1.0, True), frames(1.0, False)])))
        events = await collect(ws, "final")
        assert events[0]["type"] == "speech"
        assert events[-1]["text"] == "Der Patient kommt."
    run_server_test(t)


def test_stop_flushes_and_acknowledges():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "start"}))
        await ws.send(pcm(frames(1.0, True)))
        await ws.send(json.dumps({"type": "stop"}))
        events = await collect(ws, "stopped")
        assert [e["text"] for e in events if e["type"] == "final"] == ["Der Patient kommt."]
    run_server_test(t)


def test_audio_before_start_starts_implicitly():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(pcm(np.concatenate([frames(1.0, True), frames(1.0, False)])))
        assert (await collect(ws, "final"))[-1]["text"] == "Der Patient kommt."
    run_server_test(t)


def test_bad_message_reports_error_and_keeps_connection():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send("kein json")
        assert (await collect(ws, "error"))[-1]["message"]
        await ws.send(json.dumps({"type": "ping"}))
        assert (await collect(ws, "pong"))[-1]["type"] == "pong"
    run_server_test(t)


def test_start_with_profile_and_punctuation():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "start", "profile": "allgemein", "punctuation": "spoken"}))
        await ws.send(pcm(np.concatenate([frames(1.0, True), frames(1.0, False)])))
        assert (await collect(ws, "final"))[-1]["text"] == "Der Patient kommt."
    run_server_test(t)


def test_bad_profile_reports_error():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "start", "profile": "kochen"}))
        assert "kochen" in (await collect(ws, "error"))[-1]["message"]
    run_server_test(t)


def test_reload_is_acknowledged():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "reload"}))
        assert (await collect(ws, "reloaded"))[-1]["type"] == "reloaded"
    run_server_test(t)


class SlowFinals:
    """Finals take long (like Whisper on a small GPU); partials are quick."""

    def __init__(self):
        self.finals = 0

    def transcribe(self, audio, prompt="", final=True):
        import time
        from tacira_engine.transcriber import Result
        if final:
            time.sleep(1.5)
            self.finals += 1
            return Result(f"Satz {self.finals} Punkt")
        return Result("Vorschau")


def test_preview_keeps_flowing_while_a_final_is_computed():
    async def main():
        engine = Engine(SlowFinals(), lambda: fake_vad)
        server = await serve(engine, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                await collect(ws, "ready")
                await ws.send(json.dumps({"type": "start"}))
                # first utterance ends, its final takes 1.5 s; meanwhile the second one is spoken.
                # 100 ms chunks in real time, like the client's microphone
                audio = np.concatenate([frames(1.0, True), frames(0.8, False), frames(1.6, True)])
                for i in range(0, len(audio), 1600):
                    await ws.send(pcm(audio[i:i + 1600]))
                    await asyncio.sleep(0.1)
                events = await collect(ws, "final", timeout=5)
                before_final = [e["type"] for e in events]
                assert before_final.count("partial") >= 2, before_final
                await ws.send(json.dumps({"type": "stop"}))
                rest = await collect(ws, "stopped", timeout=6)
                texts = [e["text"] for e in events + rest if e["type"] == "final"]
                assert texts == ["Satz 1.", " Satz 2."]
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(main())


def test_provisional_text_reaches_client_before_final():
    from tests.test_session import TwoPhase

    async def main():
        engine = Engine(TwoPhase(["Der Patient komt Punkt"], ["Der Patient kommt Punkt"]), lambda: fake_vad)
        server = await serve(engine, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                await collect(ws, "ready")
                await ws.send(json.dumps({"type": "start"}))
                await ws.send(pcm(np.concatenate([frames(1.0, True), frames(1.0, False)])))
                events = await collect(ws, "final")
                kinds = [e["type"] for e in events]
                assert kinds.index("provisional") < kinds.index("final")
                assert events[kinds.index("provisional")]["text"] == "Der Patient komt."
                assert events[-1]["text"] == "Der Patient kommt."
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(main())


def test_start_with_speed():
    async def t(ws):
        await collect(ws, "ready")
        await ws.send(json.dumps({"type": "start", "speed": "turbo"}))
        assert "turbo" in (await collect(ws, "error"))[-1]["message"]
    run_server_test(t)

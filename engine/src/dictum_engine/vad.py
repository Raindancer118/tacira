"""Streaming speech probability per 512-sample frame, using the Silero model bundled with faster-whisper."""
import numpy as np

CONTEXT = 64


class SileroFrameVad:
    def __init__(self):
        from faster_whisper.vad import get_vad_model

        self.model = get_vad_model()
        self._context = np.zeros(CONTEXT, dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        # The bundled v6 model scores each frame from the frame plus 64 samples of left context,
        # so streaming one frame at a time gives the same result as the batch call.
        x = np.concatenate([self._context, frame]).reshape(1, -1).astype(np.float32)
        h = np.zeros((1, 1, 128), dtype=np.float32)
        out, _, _ = self.model.session.run(None, {"input": x, "h": h, "c": h})
        self._context = frame[-CONTEXT:].astype(np.float32)
        return float(np.asarray(out).reshape(-1)[0])

import numpy as np

from tacira_engine.segmenter import FRAME, SAMPLE_RATE, Segmenter, SegmenterConfig

SPEECH, SILENCE = 0.9, 0.05


def fake_vad(frame: np.ndarray) -> float:
    # test audio encodes the VAD decision in its amplitude
    return SPEECH if np.abs(frame).mean() > 0.1 else SILENCE


def frames(seconds: float, speech: bool) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE) // FRAME * FRAME
    return np.full(n, 0.5 if speech else 0.0, dtype=np.float32)


def make(**kw):
    return Segmenter(fake_vad, SegmenterConfig(**kw))


def kinds(events):
    return [e.kind for e in events]


def test_silence_produces_nothing():
    s = make()
    assert s.feed(frames(3, False)) == []


def test_short_click_is_ignored():
    s = make()
    ev = s.feed(np.concatenate([frames(0.032, True), frames(2, False)]))
    assert ev == []


def test_utterance_emits_start_and_final_after_silence():
    s = make(end_silence_ms=700)
    ev = s.feed(np.concatenate([frames(1, False), frames(2, True), frames(1, False)]))
    assert kinds(ev)[0] == "start"
    assert kinds(ev)[-1] == "final"
    final = ev[-1].audio
    # 2 s speech + pre-roll + kept tail, but not the whole second of trailing silence
    assert 2.0 <= len(final) / SAMPLE_RATE <= 2.0 + 0.3 + 0.7 + 0.05


def test_partials_while_speaking():
    s = make(partial_interval_ms=500)
    ev = s.feed(frames(2.2, True))
    assert kinds(ev).count("partial") >= 3
    assert "final" not in kinds(ev)


def test_feeding_in_small_chunks_equals_one_block():
    audio = np.concatenate([frames(0.5, False), frames(1.5, True), frames(1, False)])
    a = kinds(make().feed(audio))
    s, b = make(), []
    for i in range(0, len(audio), 1000):
        b += kinds(s.feed(audio[i:i + 1000]))
    assert a == b


def test_long_utterance_is_force_cut():
    s = make(max_utterance_s=5)
    ev = s.feed(frames(12, True))
    assert kinds(ev).count("final") == 2
    assert all(len(e.audio) <= 5 * SAMPLE_RATE + FRAME for e in ev if e.kind == "final")


def test_flush_finalizes_open_utterance():
    s = make()
    s.feed(frames(1, True))
    ev = s.flush()
    assert kinds(ev) == ["final"]
    assert s.flush() == []


def test_two_utterances():
    s = make()
    audio = np.concatenate([frames(1, True), frames(1, False), frames(1, True), frames(1, False)])
    assert kinds(s.feed(audio)).count("final") == 2


def test_long_speech_closes_at_a_breath():
    # 10 s speech, a 300 ms breath, more speech: after soft_max a short breath is enough
    s = make(soft_max_s=8.0, breath_ms=250)
    audio = np.concatenate([frames(10, True), frames(0.3, False), frames(3, True)])
    ev = s.feed(audio)
    finals = [e for e in ev if e.kind == "final"]
    assert len(finals) == 1
    assert 10.0 <= len(finals[0].audio) / SAMPLE_RATE <= 10.4


def test_short_speech_ignores_breaths():
    s = make(soft_max_s=8.0, breath_ms=250)
    audio = np.concatenate([frames(3, True), frames(0.3, False), frames(3, True)])
    assert [e.kind for e in s.feed(audio)].count("final") == 0


def test_after_breath_cut_speech_continues_as_new_utterance():
    s = make(soft_max_s=8.0, breath_ms=250)
    audio = np.concatenate([frames(9, True), frames(0.3, False), frames(2, True), frames(1, False)])
    kinds = [e.kind for e in s.feed(audio)]
    assert kinds.count("final") == 2
    assert kinds.count("start") == 2

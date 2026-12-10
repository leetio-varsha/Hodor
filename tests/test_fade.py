import numpy as np

from hodor.fade import Fader

RATE = 24000
CHUNK = (np.ones(RATE // 25, dtype="<i2") * 10000).tobytes()  # 40 ms of a constant level


def level(audio):
    return float(np.abs(np.frombuffer(audio, dtype="<i2")).mean())


def test_untouched_at_full_volume():
    f = Fader()
    assert f.shape(CHUNK, RATE) is CHUNK


def test_duck_fades_to_silence_then_pauses():
    f = Fader()
    f.duck(seconds=0.2)
    levels = []
    while not f.paused:
        levels.append(level(f.shape(CHUNK, RATE)))
    assert len(levels) in (5, 6)  # 0.2 s in 40 ms chunks, give or take float rounding
    assert levels == sorted(levels, reverse=True) and levels[-1] < 1500
    assert f.gain == 0.0 and f.playing


def test_resume_fades_back_in():
    f = Fader()
    f.duck(seconds=0.04)
    f.shape(CHUNK, RATE)
    assert f.paused
    f.resume()
    assert not f.paused
    up = [level(f.shape(CHUNK, RATE)) for _ in range(6)]
    assert up == sorted(up) and up[-1] == 10000 and f.gain == 1.0


def test_reset_is_full_volume_at_once():
    f = Fader()
    f.duck(seconds=0.04)
    f.shape(CHUNK, RATE)
    f.reset()
    assert not f.paused and f.shape(CHUNK, RATE) is CHUNK

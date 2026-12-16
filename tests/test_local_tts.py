import asyncio
import shutil

import pytest

from hodor.local_tts import SAY_SAMPLE_RATE, say_pcm

pytestmark = pytest.mark.skipif(not shutil.which("say"), reason="needs the macOS say command")


def test_say_gives_speech_as_pcm():
    pcm = asyncio.run(say_pcm("Привет, я на связи."))
    seconds = len(pcm) / 2 / SAY_SAMPLE_RATE
    assert 0.5 < seconds < 5 and any(pcm)


def test_a_phrase_that_begins_with_a_dash_is_still_text():
    assert len(asyncio.run(say_pcm("-v Alex не опция, а слова."))) > SAY_SAMPLE_RATE


def test_the_installed_voices_are_listed_with_their_language():
    from hodor.local_tts import say_voices

    voices = say_voices()
    assert voices and all(len(loc) >= 5 for loc in voices.values())


def test_an_unknown_voice_is_refused_at_the_start():
    from hodor.local_tts import SayTTSService

    with pytest.raises(RuntimeError, match="NoSuchVoiceAtAll"):
        SayTTSService(voice="NoSuchVoiceAtAll")


def test_quote_marks_are_not_given_to_the_voice():
    from hodor.local_tts import for_say

    assert for_say("Отправить в Home: «смерджи пулл-реквест»? Скажи «подтверждаю».") == \
        "Отправить в Home: смерджи пулл-реквест? Скажи подтверждаю."
    assert for_say('Он сказал "да" и “нет”.') == "Он сказал да и нет."


def _has(path):
    from hodor.local_tts import TTS_DIR

    return (TTS_DIR / path).exists()


@pytest.mark.skipif(not _has("silero/v5_ru.pt"), reason="needs the Silero model")
def test_silero_speaks_latin_names_and_numbers_through_speakable():
    pytest.importorskip("torch", reason="needs the local-tts group")
    from hodor.local_tts import SileroTTSService
    from hodor.speakable import speakable

    tts = SileroTTSService(voice="eugene")
    plain, rate = tts._synth(speakable("ждёт тебя"))
    named, _ = tts._synth(speakable("Zoria ждёт тебя 7 минут"))
    assert len(named) > len(plain) * 1.5  # the name and the number are spoken, not dropped
    assert tts._synth("42 OK")[0] == b""  # nothing Russian to say: silence, not an error
    with pytest.raises(RuntimeError, match="нет голоса"):
        SileroTTSService(voice="george")


@pytest.mark.skipif(not _has("piper/ru_RU-dmitri-medium.onnx"), reason="needs the Piper voice")
def test_piper_speaks_and_names_the_voices_it_has():
    pytest.importorskip("piper", reason="needs the local-tts group")
    from hodor.local_tts import PiperLocalTTSService

    pcm, rate = PiperLocalTTSService(voice="dmitri")._synth("Привет, я на связи.")
    assert 0.5 < len(pcm) / 2 / rate < 5
    with pytest.raises(RuntimeError, match="dmitri"):
        PiperLocalTTSService(voice="nobody")


def test_an_unknown_kind_of_voice_is_refused():
    from hodor.local_tts import local_voice

    with pytest.raises(RuntimeError, match="silero, piper, say"):
        local_voice("robot")

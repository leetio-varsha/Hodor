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

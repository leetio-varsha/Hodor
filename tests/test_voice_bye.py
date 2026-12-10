import pytest

from hodor.voice import _BYE


@pytest.mark.parametrize("text", ["Ходор, спи.", "спи", "Э-э-э, Ходор спи.", "Ну, ходор, пока!", "ээ отбой", "Ладно, спи"])
def test_sleep_phrases(text):
    assert _BYE.match(text.strip())


@pytest.mark.parametrize("text", ["подожди пока", "Ходор, не спи", "пока не отправляй", "так, отправь в Зорию"])
def test_not_sleep(text):
    assert not _BYE.match(text.strip())


from hodor.voice import _STOP  # noqa: E402


@pytest.mark.parametrize("text", ["Стоп.", "стоп", "Ходор, стоп!", "Э-э, хватит", "Тихо", "ну стой", "Stop."])
def test_stop_phrases(text):
    assert _STOP.match(text.strip())


@pytest.mark.parametrize("text", ["стоп, отправь в Зорию", "не останавливайся", "Ходор, спи"])
def test_not_stop(text):
    assert not _STOP.match(text.strip())


from hodor.voice import news_phrase  # noqa: E402


def test_news_phrase():
    assert news_phrase(["Zoria: готово."]) == "Кстати, пока мы говорили: Zoria: готово."
    many = news_phrase([f"S{i}: готово." for i in range(5)])
    assert many.startswith("Кстати, пока мы говорили: S0: готово. S1: готово. S2: готово.")
    assert many.endswith("И ещё 2 по сессиям.")
    assert news_phrase(["Zoria: готово."], after_call=True) == "Пока ты был на звонке: Zoria: готово."


from hodor.voice import command_of, spoken_names  # noqa: E402


@pytest.mark.parametrize("text,command", [
    ("Стоп! Ходор, спи.", "bye"), ("Стоп. Стоп!", "stop"), ("Ходор. Стоп.", "stop"), ("Подожди.", "wait"),
    ("Э-э, погоди", "wait"), ("Ходор, спи.", "bye"), ("Подожди, я уже понял, расскажи про Аргус.", None),
    ("стоп, отправь в Зорию", None), ("Стоп. Расскажи про Аргус.", None), ("Ходор.", None), ("подожди пока", None),
])
def test_command_of(text, command):
    assert command_of(text) == command


def test_spoken_names():
    names = spoken_names(["Zoria", "Polaris", "Teachcraft", "Argus", "Зория 2", "t8"])
    assert names[:2] == ["Zoria", "Зория"]
    assert {"Поларис", "Тичкрафт", "Аргус"} <= set(names)
    assert names.count("Зория") == 1


def test_strip_leading_stop():
    from hodor.voice import _STOP_SENTENCE, strip_leading_stop

    assert strip_leading_stop("Стоп! Что там с Зорией, Ходор?") == "Что там с Зорией, Ходор?"
    assert strip_leading_stop("Стоп. Стоп! Да.") == "Да."
    assert strip_leading_stop("Стоп.") == "Стоп."
    assert strip_leading_stop("стоп, отправь в Зорию") == "стоп, отправь в Зорию"
    assert _STOP_SENTENCE.search("Стоп! Да.") and _STOP_SENTENCE.search("Да. Стоп.")
    assert not _STOP_SENTENCE.search("скажи Зории стоп машина")


def test_strip_keyterm_echo():
    from hodor.voice import strip_keyterm_echo

    terms = ["Ходор", "Ходор, спи", "спи", "отбой", "стоп", "Polaris", "Поларис", "Argus", "Аргус", "Zoria", "Зория"]
    heard = "А-а-а, извини, давай ещё раз. Айходор, спи, спи, отбой, стоп, Polaris, Поларис, Argus, Аргус, Zoria, Зория."
    assert strip_keyterm_echo(heard, terms) == "А-а-а, извини, давай ещё раз. Айходор"
    for said in ("Что там в Зории, Ходор?", "Стоп! Ходор, спи.", "Сравни Zoria, Argus и Polaris.", "Стоп, стоп, стоп."):
        assert strip_keyterm_echo(said, terms) == said.strip(" ,;"), said
    assert strip_keyterm_echo("спи, отбой, стоп, Аргус", terms) == ""

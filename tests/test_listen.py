from hodor.listen import Voice, verdict


def test_verdict():
    assert verdict(None) is Voice.SHORT
    assert verdict(0.3) is Voice.OTHER
    assert verdict(0.39) is Voice.OTHER
    assert verdict(0.45) is Voice.UNSURE
    assert verdict(0.5) is Voice.OWNER
    assert verdict(0.7) is Voice.OWNER


def test_words_besides_name():
    from hodor.listen import words_besides_name

    assert words_besides_name("Эй, Ходор.") == []
    assert words_besides_name("и ходор") == []
    assert words_besides_name("Hey, Hodor!") == []
    assert words_besides_name("Ходор, ты тут?") == ["ты", "тут"]
    assert words_besides_name("прочитай дословно последний ответ ходер")[:2] == ["прочитай", "дословно"]


def test_awake_stop_is_the_whole_utterance():
    from hodor.listen import AWAKE_STOP

    for heard in ("стоп", "ходор стоп", "с топ", "стоп стоп", "хватит"):
        assert AWAKE_STOP.match(heard), heard
    for heard in ("скажи зории стоп", "стоп машина", "не стоп", ""):
        assert not AWAKE_STOP.match(heard), heard

import pytest

from hodor.gate import Level, answer, assess, risky_words


@pytest.mark.parametrize("text", [
    "смерджи пулл-реквест", "мерджи", "запушь в main", "git push --force",
    "задеплой на прод", "выкати релиз", "удали ветку feature", "снеси базу",
    "накати миграцию", "напиши ему в слак", "отправь в телеграм", "сделай refund",
    "открой PR", "drop table users", "rm -rf build", "поменяй токен", "переведи деньги",
])
def test_risky_needs_code_word(text):
    level, reason = assess(text, target_state="done")
    assert level == Level.CODE_WORD, (text, reason)


@pytest.mark.parametrize("text", [
    "продолжай", "продолжай работу", "продумай план", "запусти тесты",
    "покажи что изменилось", "ставь проверку на ночь", "исправь опечатку в README",
    "сделай ревью", "почему упал гейт", "продукт-менеджер просил так",
])
def test_ordinary_is_cancel_window(text):
    level, reason = assess(text, target_state="done")
    assert level == Level.WINDOW, (text, reason, risky_words(text))


def test_blocked_agent_asks():
    assert assess("1", target_state="blocked")[0] == Level.ASK


def test_unclear_asks():
    assert assess("продолжай", target_state="idle", ambiguous=True)[0] == Level.ASK
    assert assess("продолжай", target_state="idle", verbatim=False)[0] == Level.ASK
    assert assess("продолжай", target_state="idle", unsure=True)[0] == Level.ASK


def test_model_can_raise_never_lower():
    assert assess("продолжай", target_state="idle", hint=3)[0] == Level.CODE_WORD
    assert assess("смерджи", target_state="idle", hint=0)[0] == Level.CODE_WORD


@pytest.mark.parametrize("text,level,expected", [
    ("да", Level.ASK, "yes"),
    ("Да, отправляй.", Level.ASK, "yes"),
    ("нет", Level.ASK, "no"),
    ("стоп", Level.WINDOW, "no"),
    ("да", Level.CODE_WORD, "other"),          # a plain yes is not enough at level 3
    ("Отправить.", Level.ASK, "yes"),
    ("Утверждаю.", Level.CODE_WORD, "yes"),      # «подтверждаю» as recognition wrote it
    ("отправить", Level.CODE_WORD, "other"),
    ("подтверждаю", Level.CODE_WORD, "yes"),
    ("Подтверждаю!", Level.CODE_WORD, "yes"),
    ("нет, не подтверждаю", Level.CODE_WORD, "no"),
    ("да, и ещё скажи Зории продолжать", Level.ASK, "other"),  # a new request, not an answer
    ("что там у Teachcraft?", Level.ASK, "other"),
])
def test_answer(text, level, expected):
    assert answer(text, level) == expected

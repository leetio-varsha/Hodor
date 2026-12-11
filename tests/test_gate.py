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


def test_without_fillers():
    from hodor.gate import without_fillers

    assert without_fillers("подготовить, э-э-э, черновик ответа в две строки прямо в ответе.") == "подготовить черновик ответа в две строки прямо в ответе."
    assert without_fillers("Э-э-э, напиши одну строку приветствия.") == "напиши одну строку приветствия."
    assert without_fillers("А-а-а, удали все файлы в папке.") == "удали все файлы в папке."
    assert without_fillers("Скажи, м-м-м, что всё готово, эм, и спроси про сроки") == "Скажи что всё готово и спроси про сроки"
    # words are left alone
    for said in ("напиши слово привет", "а что там с тестами?", "мама мыла раму", "э"):
        assert without_fillers(said) == said


def test_a_letter_is_risky_only_when_sent():
    from hodor.gate import Level, assess

    def level(text):
        return assess(text, target_state="idle")[0]

    for drafted in ("напиши черновик письма Роману", "подготовь ответ на письмо Романа в две строки",
                    "прочитай последнее письмо", "что там в почте", "сделай письмо короче", "почти готово, продолжай"):
        assert level(drafted) == Level.WINDOW, drafted
    for sent in ("отправь письмо Роману", "ответь на письмо Романа", "пошли это ему на почту", "перешли письмо Ольге",
                 "send the email", "напиши черновик письма и отправь"):
        assert level(sent) == Level.CODE_WORD, sent
    # the other channels to people are untouched
    for other in ("напиши ему в слак", "скажи в телеграме что готово"):
        assert level(other) == Level.CODE_WORD, other


def test_money_is_risky_when_moved_not_when_mentioned():
    from hodor.gate import risky_words

    for mention in (
        "Как мы можем это делать локально, чтобы не использовать квоту и не платить деньги?",
        "посчитай, сколько денег уходит на озвучку" , "какой у нас бюджет на месяц",
        "покажи счёт за ноябрь", "проверь счётчик кредитов", "что там с биллингом", "сколько денег мы потратили и сколько списали",
    ):
        assert risky_words(mention) == [], mention
    for act in (
        "переведи деньги подрядчику", "оплати счёт", "выстави счёт клиенту", "верни деньги за заказ",
        "купи ещё кредитов с бюджета", "сделай возврат", "спиши деньги с карты", "отправь клиенту инвойс",
    ):
        assert risky_words(act), act

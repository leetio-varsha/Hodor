from hodor.speakable import number, speakable


def test_numbers_in_words():
    assert number(0) == "ноль"
    assert number(21) == "двадцать один"
    assert number(1000) == "одна тысяча"
    assert number(2002) == "две тысячи два"
    assert number(14445) == "четырнадцать тысяч четыреста сорок пять"
    assert number(40000) == "сорок тысяч"
    assert number(1_000_000) == "один миллион"
    assert number(5_011_000) == "пять миллионов одиннадцать тысяч"


def test_a_phrase_for_a_voice_that_reads_only_russian():
    assert speakable("Zoria ждёт тебя: она заблокирована.") == "Зория ждёт тебя: она заблокирована."
    assert speakable("Отправить в Home: «смерджи пулл-реквест»? Скажи «подтверждаю».") == \
        "Отправить в Хоум: смерджи пулл-реквест? Скажи подтверждаю."
    assert speakable("Израсходовано 14 445 символов из 40 000, это 36%.") == \
        "Израсходовано четырнадцать тысяч четыреста сорок пять символов из сорок тысяч, это тридцать шесть процентов."
    assert speakable("Polaris и Teachcraft работают, PR 28 открыт.") == \
        "Поларис и Тичкрафт работают, пи-ар двадцать восемь открыт."


def test_unknown_latin_words_are_spelled_not_dropped():
    out = speakable("Сессия Qwerty закончила, версия 2.5.")
    assert "Qwerty" not in out and "кверти" in out and "два и пять" in out
    assert speakable("Сервер ABC ответил.") == "Сервер а-б-к ответил."


def test_russian_text_passes_untouched():
    t = "Все тесты прошли, замок с ветки снят, и я всё ещё жду ответа по плану."
    assert speakable(t) == t

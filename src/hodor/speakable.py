"""Text as a local voice needs it.

ElevenLabs reads anything. The voices made on this machine do not: Silero drops Latin
words and digits without a sound («Zoria ждёт тебя» comes out as «ждёт тебя»), Piper
garbles Latin names, the macOS voice says "backslash" for «. Measured by sending their
speech back through recognition, 2026-12-11.
"""

from __future__ import annotations

import re

from .focus import russian

# Names and work words as the owner says them; anything else Latin is spelled by `russian`.
SPOKEN = {
    "zoria": "Зория", "polaris": "Поларис", "teachcraft": "Тичкрафт", "home": "Хоум", "herdr": "Хёрдер",
    "hodor": "Ходор", "claude": "Клод", "kimi": "Кими", "argus": "Аргус", "tiho": "Тихо", "sito": "Сито",
    "sufler": "Суфлёр", "code": "код",
    "pr": "пи-ар", "mr": "эм-ар", "api": "а-пи-ай", "ui": "ю-ай", "ci": "си-ай", "main": "мейн", "develop": "девелоп",
    "review": "ревью", "deploy": "деплой", "readme": "ридми", "merge": "мердж", "commit": "коммит", "push": "пуш",
    "pull": "пулл", "request": "реквест", "branch": "бранч", "test": "тест", "tests": "тесты", "bug": "баг",
    "fix": "фикс", "release": "релиз", "backend": "бэкенд", "frontend": "фронтенд", "docker": "докер",
    "github": "гитхаб", "gitlab": "гитлаб", "slack": "слак", "jira": "джира", "telegram": "телеграм",
}
_QUOTES = str.maketrans("", "", "«»“”„‟\"")

_ONES = ("ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать "
         "четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать").split()
_TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто")
_HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот")
_BIG = ((10**9, ("миллиард", "миллиарда", "миллиардов"), False), (10**6, ("миллион", "миллиона", "миллионов"), False),
        (10**3, ("тысяча", "тысячи", "тысяч"), True))


def _form(n: int, forms: tuple[str, str, str]) -> str:
    n %= 100
    if 10 < n < 20:
        return forms[2]
    return forms[0] if n % 10 == 1 else forms[1] if 1 < n % 10 < 5 else forms[2]


def _below_1000(n: int, feminine: bool = False) -> list[str]:
    words = [_HUNDREDS[n // 100]] if n >= 100 else []
    n %= 100
    if n >= 20:
        words.append(_TENS[n // 10])
        n %= 10
        if not n:
            return words
    if n or not words:
        words.append({1: "одна", 2: "две"}.get(n, _ONES[n]) if feminine else _ONES[n])
    return words


def number(n: int) -> str:
    """A whole number in words, in the nominative («14445» -> «четырнадцать тысяч четыреста
    сорок пять»). Cases are not declined: «из сорок тысяч» is understood, if not literary."""
    if n >= 10**12:
        return " ".join(_ONES[int(d)] for d in str(n))
    words: list[str] = []
    for power, forms, feminine in _BIG:
        k, n = divmod(n, power)
        if k:
            words += _below_1000(k, feminine) + [_form(k, forms)]
    return " ".join(words + (_below_1000(n) if n or not words else []))


def _latin(m: re.Match) -> str:
    word = m.group()
    known = SPOKEN.get(word.lower())
    if known:
        return known
    if len(word) <= 3 and word.isupper():  # an abbreviation is read by letters; leave the rest to `russian`
        return "-".join(russian(c) for c in word)
    # Polaris, TeachCraft: one word to the ear
    return russian(word)


def speakable(text: str) -> str:
    """`text` for a voice that reads only Russian letters: no quote marks, numbers in
    words, Latin words in Cyrillic."""
    text = text.translate(_QUOTES).replace("%", " процентов")
    text = re.sub(r"(?<=\d)[   ](?=\d{3}(?!\d))", "", text)   # 14 445 -> 14445
    text = re.sub(r"(\d+)[.,](\d+)", lambda m: f"{number(int(m[1]))} и {number(int(m[2]))}", text)
    text = re.sub(r"\d+", lambda m: number(int(m.group())), text)
    text = re.sub(r"[A-Za-z]+", _latin, text)
    return re.sub(r"\s{2,}", " ", text).strip()

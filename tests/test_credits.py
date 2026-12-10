import time

from hodor import credits
from hodor.credits import Credits, days, warning


def C(used, limit=40000, in_days=30):
    return Credits(used, limit, time.time() + in_days * 86400)


def test_days_in_russian():
    assert [days(n) for n in (1, 2, 5, 11, 21, 22, 30)] == ["1 день", "2 дня", "5 дней", "11 дней", "21 день", "22 дня", "30 дней"]


def test_warning_once_per_threshold():
    assert warning(C(11236), []) is None                       # 28%
    top, text = warning(C(30500), [])
    assert top == 75 and "три четверти" in text and "через 30 дней" in text
    assert warning(C(31000), [75]) is None                     # said already
    assert warning(C(36500), [75])[0] == 90
    assert warning(C(39000), [])[0] == 97                      # straight to the last one
    assert warning(C(39500), [97]) is None
    assert warning(C(30500), [90]) is None                     # (the counter never goes back within a period)


def test_a_new_period_starts_clean(tmp_path, monkeypatch):
    monkeypatch.setattr(credits, "STATE", tmp_path / "credits.json")
    old, new = C(39000, in_days=1), C(100, in_days=31)
    credits.save_warned(old, [75, 97])
    assert credits.load_warned(old) == [75, 97]
    assert credits.load_warned(new) == []


def test_line_for_the_model():
    assert C(11236, in_days=30).line() == "израсходовано 28% месячного лимита, обновится через 30 дней"

# -*- coding: utf-8 -*-
"""Тесты ISO-чётности недель."""
import datetime as dt

from bellsplayer.week_parity import iso_week_number, week_label, week_number


def test_known_dates():
    # 2026-11-27 (пятница) — ISO-неделя 48 (чётная) -> Неделя 1
    assert iso_week_number(dt.date(2026, 11, 27)) == 48
    assert week_number(dt.date(2026, 11, 27)) == 1

    # 2026-11-23 (понедельник) — та же ISO-неделя 48
    assert week_number(dt.date(2026, 11, 23)) == 1

    # Следующая неделя: 2026-11-30 (пн) — ISO 49 (нечётная) -> Неделя 2
    assert iso_week_number(dt.date(2026, 11, 30)) == 49
    assert week_number(dt.date(2026, 11, 30)) == 2


def test_invert():
    d = dt.date(2026, 11, 27)
    assert week_number(d, invert=True) == 2
    assert week_number(dt.date(2026, 11, 30), invert=True) == 1


def test_label_format():
    assert week_label(dt.date(2026, 11, 27)) == "Неделя 1 (ISO 48)"


def test_monday_is_first_day():
    # Понедельник всегда начинает ISO-неделю
    monday = dt.date(2026, 11, 23)
    assert monday.isoweekday() == 1
    sunday = dt.date(2026, 11, 29)
    assert sunday.isoweekday() == 7
    assert week_number(monday) == week_number(sunday) == 1


def test_year_boundary():
    # 2027-01-01 (пятница) относится к ISO-неделе 53 года 2026 (нечётная)
    assert iso_week_number(dt.date(2027, 1, 1)) == 53
    assert week_number(dt.date(2027, 1, 1)) == 2
    # 2028-01-03 (понедельник) — ISO-неделя 1 2028 года
    assert iso_week_number(dt.date(2028, 1, 3)) == 1
    assert week_number(dt.date(2028, 1, 3)) == 2

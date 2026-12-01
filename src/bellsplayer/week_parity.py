# -*- coding: utf-8 -*-
"""Чётность недель по ISO 8601 (двухнедельный режим).

Правило (ТЗ 5.1): чётная ISO-неделя -> Неделя 1, нечётная -> Неделя 2.
Понедельник — первый день недели. Галочка «Инвертировать чётность»
меняет недели местами.
"""
from __future__ import annotations

import datetime as _dt


def iso_week_number(date: _dt.date) -> int:
    """Номер недели по ISO 8601 (1..53)."""
    return date.isocalendar()[1]


def week_number(date: _dt.date, invert: bool = False) -> int:
    """Номер «Недели 1/2» для указанной даты.

    чётная ISO -> 1, нечётная -> 2; при invert меняются местами.
    """
    iso = iso_week_number(date)
    week = 1 if iso % 2 == 0 else 2
    if invert:
        week = 3 - week
    return week


def week_label(date: _dt.date, invert: bool = False) -> str:
    """Строка для индикатора: «Неделя 1 (ISO 48)»."""
    return "Неделя %d (ISO %d)" % (week_number(date, invert), iso_week_number(date))


DAY_SHORT = {1: "Пн", 2: "Вт", 3: "Ср", 4: "Чт", 5: "Пт", 6: "Сб", 7: "Вс"}
DAY_FULL = {
    1: "Понедельник", 2: "Вторник", 3: "Среда", 4: "Четверг",
    5: "Пятница", 6: "Суббота", 7: "Воскресенье",
}
DAY_TO_NUM = {v.lower(): k for k, v in DAY_SHORT.items()}
DAY_TO_NUM.update({v.lower(): k for k, v in DAY_FULL.items()})
# Английские сокращения — на случай импорта чужих CSV
for i, en in enumerate(
    ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], start=1
):
    DAY_TO_NUM[en] = i
    DAY_TO_NUM[en[:3]] = i

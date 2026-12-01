# -*- coding: utf-8 -*-
"""Тесты модели расписания и CSV."""
import pytest

from bellsplayer.schedule_model import (
    Schedule, ScheduleEntry, export_csv, normalize_time, parse_csv_file,
    parse_csv_text,
)


# ------------------------------------------------------------ normalize_time
def test_normalize_time():
    assert normalize_time("08:00") == "08:00"
    assert normalize_time("8:5") == "08:05"
    assert normalize_time(" 23:59 ") == "23:59"
    with pytest.raises(ValueError):
        normalize_time("24:00")
    with pytest.raises(ValueError):
        normalize_time("12:60")
    with pytest.raises(ValueError):
        normalize_time("8ч00м")


# ----------------------------------------------------------------- save/load
def test_schedule_roundtrip(tmp_path):
    p = tmp_path / "schedule.json"
    s = Schedule(entries=[
        ScheduleEntry(week=1, day=1, time="08:00", type="урок"),
        ScheduleEntry(week=2, day=5, time="14:30", type="перемена",
                      musical=True, comment="после 5 урока"),
    ])
    s.save(p)
    loaded, warn = Schedule.load(p)
    assert warn is None
    assert len(loaded.entries) == 2
    e2 = loaded.entries[1]
    assert (e2.week, e2.day, e2.time, e2.type, e2.musical, e2.comment) == (
        2, 5, "14:30", "перемена", True, "после 5 урока"
    )


def test_schedule_broken_returns_default(tmp_path):
    p = tmp_path / "schedule.json"
    p.write_text("{ это не json", encoding="utf-8")
    loaded, warn = Schedule.load(p)
    assert loaded.entries == []
    assert warn and "повреждён" in warn


def test_schedule_missing_file(tmp_path):
    loaded, warn = Schedule.load(tmp_path / "nope.json")
    assert loaded.entries == []
    assert warn is None


# --------------------------------------------------------------------- CSV
CSV_TEXT = (
    "День;Время;Тип;Музыкальная;Включено;Комментарий\n"
    "Пн;08:00;урок;нет;да;\n"
    "Вт;08:55;перемена;да;да;после 1 урока\n"
    "Ср;10:05;урок;нет;нет;отключён\n"
)


def test_parse_csv_basic():
    entries, errors = parse_csv_text(CSV_TEXT)
    assert errors == []
    assert len(entries) == 3
    assert entries[0].day == 1 and entries[0].time == "08:00"
    assert entries[1].musical is True
    assert entries[2].enabled is False


def test_csv_roundtrip(tmp_path):
    entries, _ = parse_csv_text(CSV_TEXT)
    p = tmp_path / "sched.csv"
    export_csv(entries, p)
    entries2, errors = parse_csv_file(p)
    assert errors == []
    assert len(entries2) == len(entries)
    for a, b in zip(entries, entries2):
        assert (a.day, a.time, a.type, a.musical, a.enabled, a.comment) == (
            b.day, b.time, b.type, b.musical, b.enabled, b.comment
        )


def test_parse_csv_errors():
    text = (
        "День;Время;Тип;Музыкальная;Включено;Комментарий\n"
        "Пн;08:00;урок;нет;да;\n"
        "Чт;25:00;урок;нет;да;\n"          # неверное время
        "Февраль;09:00;урок;нет;да;\n"      # неверный день
        "Пт;10:00;дискотека;нет;да;\n"      # неверный тип
        "Сб;11:00;урок;нет;да;\n"
    )
    entries, errors = parse_csv_text(text)
    assert len(entries) == 2  # Пн и Сб
    assert len(errors) == 3
    assert any("Строка 3" in e for e in errors)
    assert any("время" in e.lower() for e in errors)


def test_parse_csv_bom_and_semicolon():
    text = "\ufeffПн;08:00;урок;да;да;с BOM"
    entries, errors = parse_csv_text(text)
    assert errors == []
    assert entries[0].musical is True


def test_csv_export_encoding_utf8_bom(tmp_path):
    entries, _ = parse_csv_text(CSV_TEXT)
    p = tmp_path / "sched.csv"
    export_csv(entries, p)
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    assert "Пн;08:00;урок".encode("utf-8") in raw


# ------------------------------------------------------------------ дубли
def test_find_duplicates():
    s = Schedule(entries=[
        ScheduleEntry(week=1, day=1, time="08:00"),
        ScheduleEntry(week=1, day=1, time="08:00"),
        ScheduleEntry(week=2, day=1, time="08:00"),
    ])
    dups = s.find_duplicates()
    assert len(dups) == 1  # третья — другая неделя, не дубль

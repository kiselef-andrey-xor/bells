# -*- coding: utf-8 -*-
"""Модель расписания звонков и импорт/экспорт CSV.

Формат schedule.json:
{
  "version": 1,
  "entries": [
    {"week": 1|2, "day": 1..7, "time": "ЧЧ:ММ", "type": "перемена"|"урок",
     "musical": bool, "enabled": true, "comment": ""}
  ]
}

В недельном режиме все строки считаются принадлежащими одной неделе
(week игнорируется при поиске срабатываний, но сохраняется в файле).
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .week_parity import DAY_TO_NUM, DAY_SHORT

TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")


def _short(exc: Exception) -> str:
    s = str(exc) or exc.__class__.__name__
    return s[:200]

TYPE_BREAK = "перемена"
TYPE_LESSON = "урок"
TYPES = (TYPE_BREAK, TYPE_LESSON)

CSV_HEADER = ["День", "Время", "Тип", "Музыкальная", "Включено", "Комментарий"]


@dataclass
class ScheduleEntry:
    week: int = 1            # 1 или 2 (в недельном режиме не используется)
    day: int = 1             # 1=Пн .. 7=Вс
    time: str = "08:00"      # "ЧЧ:ММ"
    type: str = TYPE_LESSON  # "урок" | "перемена"
    musical: bool = False    # музыкальная перемена
    enabled: bool = True
    comment: str = ""

    def __post_init__(self) -> None:
        if self.week not in (1, 2):
            self.week = 1
        if not (1 <= int(self.day) <= 7):
            self.day = 1
        if self.type not in TYPES:
            self.type = TYPE_LESSON
        self.time = normalize_time(self.time)

    @property
    def minutes(self) -> int:
        h, m = self.time.split(":")
        return int(h) * 60 + int(m)

    def sort_key(self):
        return (self.day, self.minutes)

    def is_duplicate_of(self, other: "ScheduleEntry") -> bool:
        """Полный дубль: тот же день, время и тип (неделя не важна)."""
        return (
            self.day == other.day
            and self.time == other.time
            and self.type == other.type
            and self.week == other.week
        )


def normalize_time(value: str) -> str:
    """Привести '8:5'/'08:00'/'8:00 ' к 'ЧЧ:ММ'; исключение при ошибке."""
    s = str(value).strip()
    m = TIME_RE.match(s)
    if not m:
        raise ValueError("Некорректное время: %r (ожидается ЧЧ:ММ)" % value)
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ValueError("Некорректное время: %r (часы 0–23, минуты 0–59)" % value)
    return "%02d:%02d" % (h, mi)


@dataclass
class Schedule:
    entries: List[ScheduleEntry] = field(default_factory=list)

    # ------------------------------------------------------------------ IO
    def to_dict(self) -> dict:
        return {
            "version": 1,
            "entries": [asdict(e) for e in self.entries],
        }

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Path) -> Tuple["Schedule", Optional[str]]:
        """Загрузка. Возвращает (schedule, warning).

        При отсутствии файла — пустое расписание без предупреждения.
        При повреждении — дефолт и предупреждение (ТЗ 5.6).
        """
        if not path.exists():
            return cls(), None
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("ожидается объект JSON")
            raw_entries = data.get("entries", [])
            entries = []
            row_errors = []
            # per-row разбор: одна битая строка (например, "time": "abc")
            # не должна стирать всё расписание — собираем корректные,
            # ошибки копим (как в CSV-импорте)
            for i, raw in enumerate(raw_entries, 1):
                try:
                    if not isinstance(raw, dict):
                        raise ValueError("строка %d: ожидается объект" % i)
                    entries.append(_entry_from_raw(raw))
                except Exception as exc:
                    row_errors.append("строка %d: %s" % (i, _short(exc)))
            sched = cls(entries=entries)
            if raw_entries and not entries:
                return sched, (
                    "В файле расписания не найдено ни одной корректной строки"
                    + (" (" + "; ".join(row_errors[:3]) + ")" if row_errors else "")
                )
            if row_errors:
                return sched, (
                    "В файле расписания пропущены битые строки: "
                    + "; ".join(row_errors[:5])
                    + (" (всего %d)" % len(row_errors) if len(row_errors) > 5 else "")
                )
            return sched, None
        except Exception as exc:  # повреждённый JSON
            return cls(), "Файл расписания повреждён (%s). Загружено пустое расписание." % _short(exc)

    def sorted_entries(self, week: int | None = None) -> List[ScheduleEntry]:
        """Отсортировать по дню/времени; week=None — все недели."""
        items = [e for e in self.entries if week is None or e.week == week]
        return sorted(items, key=ScheduleEntry.sort_key)

    # -------------------------------------------------------------- helper
    def find_duplicates(self) -> List[Tuple[ScheduleEntry, ScheduleEntry]]:
        """Полные дубли (день+время+тип+неделя) — предупреждение, не блок."""
        seen: dict = {}
        dups = []
        for e in self.entries:
            key = (e.week, e.day, e.time, e.type)
            if key in seen:
                dups.append((seen[key], e))
            else:
                seen[key] = e
        return dups


def _entry_from_raw(raw: dict) -> ScheduleEntry:
    day = raw.get("day", 1)
    if isinstance(day, str):
        day = DAY_TO_NUM.get(day.strip().lower(), 1)
    return ScheduleEntry(
        week=int(raw.get("week", 1)),
        day=int(day),
        time=normalize_time(raw.get("time", "08:00")),
        type=raw.get("type", TYPE_LESSON),
        musical=bool(raw.get("musical", False)),
        enabled=bool(raw.get("enabled", True)),
        comment=str(raw.get("comment", "")),
    )


# --------------------------------------------------------------------- CSV
def export_csv(entries: Iterable[ScheduleEntry], path: Path) -> None:
    """Экспорт CSV: UTF-8 с BOM, разделитель ';', колонки = колонки таблицы."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(CSV_HEADER)
        for e in entries:
            w.writerow([
                DAY_SHORT[e.day],
                e.time,
                e.type,
                "да" if e.musical else "нет",
                "да" if e.enabled else "нет",
                e.comment,
            ])


def parse_csv_text(text: str) -> Tuple[List[ScheduleEntry], List[str]]:
    """Разобрать CSV из строки. Возвращает (записи, ошибки_строк).

    Ошибки — человекочитаемые строки вида «Строка 3: …».
    Корректные строки собираются даже при наличии ошибок в других.
    """
    errors: List[str] = []
    entries: List[ScheduleEntry] = []
    reader = csv.reader(io.StringIO(text), delimiter=";")
    rows = list(reader)
    if not rows:
        return [], ["Файл пуст"]

    # Ищем заголовок: строка, где первая ячейка похожа на «День»
    start = 0
    header = rows[0]
    first = (header[0] or "").strip().lower() if header else ""
    if first in ("день", "day"):
        start = 1

    for idx, row in enumerate(rows[start:], start=start + 1):
        if not row or all(not (c or "").strip() for c in row):
            continue  # пустая строка
        # Убираем BOM из первой ячейки
        if row and row[0]:
            row = [row[0].lstrip("\ufeff")] + list(row[1:])
        cells = [c.strip() for c in row]
        # Дополняем недостающие колонки
        while len(cells) < 6:
            cells.append("")
        day_s, time_s, type_s, musical_s, enabled_s, comment = cells[:6]

        # День
        day = DAY_TO_NUM.get(day_s.lower())
        if day is None:
            errors.append("Строка %d: неизвестный день недели «%s»" % (idx, day_s))
            continue
        # Время
        try:
            time_v = normalize_time(time_s)
        except ValueError as exc:
            errors.append("Строка %d: %s" % (idx, exc))
            continue
        # Тип
        type_l = type_s.lower()
        if type_l in ("перемена", "перем", "break"):
            etype = TYPE_BREAK
        elif type_l in ("урок", "lesson"):
            etype = TYPE_LESSON
        else:
            errors.append("Строка %d: неизвестный тип «%s» (урок или перемена)" % (idx, type_s))
            continue
        try:
            entry = ScheduleEntry(
                week=1,
                day=day,
                time=time_v,
                type=etype,
                musical=_parse_bool(musical_s, default=False),
                enabled=_parse_bool(enabled_s, default=True),
                comment=comment,
            )
        except ValueError as exc:
            errors.append("Строка %d: %s" % (idx, exc))
            continue
        entries.append(entry)

    return entries, errors


def parse_csv_file(path: Path) -> Tuple[List[ScheduleEntry], List[str]]:
    """Читает CSV-файл (UTF-8 с BOM или без) и парсит его."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1251", errors="replace")
        return parse_csv_text(text)
    return parse_csv_text(text)


def _parse_bool(s: str, default: bool) -> bool:
    l = s.strip().lower()
    if l in ("да", "1", "true", "yes", "y", "+", "вкл"):
        return True
    if l in ("нет", "0", "false", "no", "n", "-", "выкл"):
        return False
    return default

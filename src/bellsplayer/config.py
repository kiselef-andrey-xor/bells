# -*- coding: utf-8 -*-
"""Конфигурация BellsPlayer (config.json рядом с exe).

Все настройки с дефолтами; повреждённый файл -> дефолты + предупреждение.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional, Tuple

from . import paths


@dataclass
class AppConfig:
    # Расписание
    schedule_mode: str = "weekly"          # "weekly" | "two_weekly"
    invert_parity: bool = False            # инвертировать чётность недель

    # Пути
    music_dir: str = ""                    # "" -> music/ рядом с exe
    music_breaks_dir: str = ""             # "" -> music_breaks/ рядом с exe

    # Музыкальные перемены
    musical_breaks_enabled: bool = False
    trim_before_next_sec: int = 60         # глушить за N с до следующего звонка (30..90)

    # Поведение
    autostart: bool = False                # HKCU Run
    start_minimized: bool = False          # запускать свёрнутым в трей
    allow_multiple_instances: bool = False
    mute_no_auto_off: bool = False         # Mute: не отключать автоматически
    mute_auto_off_hours: float = 12.0      # автоснятие Mute через N часов

    # Состояние (восстанавливается между запусками)
    muted: bool = False
    mute_until_iso: Optional[str] = None   # ISO-время, когда Mute снимется сам

    def __post_init__(self) -> None:
        if self.schedule_mode not in ("weekly", "two_weekly"):
            self.schedule_mode = "weekly"
        try:
            v = int(self.trim_before_next_sec)
        except (TypeError, ValueError):
            v = 60
        self.trim_before_next_sec = max(30, min(90, v))
        try:
            h = float(self.mute_auto_off_hours)
        except (TypeError, ValueError):
            h = 12.0
        self.mute_auto_off_hours = max(1.0, min(48.0, h))

    # ------------------------------------------------------------- helpers
    @property
    def is_two_weekly(self) -> bool:
        return self.schedule_mode == "two_weekly"

    def music_path(self) -> Path:
        return Path(self.music_dir) if self.music_dir else paths.default_music_dir()

    def music_breaks_path(self) -> Path:
        return (
            Path(self.music_breaks_dir)
            if self.music_breaks_dir
            else paths.default_music_breaks_dir()
        )

    def to_dict(self) -> dict:
        return asdict(self)

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Path) -> Tuple["AppConfig", Optional[str]]:
        """Загрузка конфига. Нет файла -> дефолты; повреждён -> дефолты + warning."""
        if not path.exists():
            return cls(), None
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict):
                raise ValueError("ожидается объект JSON")
            defaults = cls()
            fields_known = {f for f in defaults.__dataclass_fields__}
            kwargs = {}
            for k, v in raw.items():
                if k in fields_known:
                    kwargs[k] = v
            return cls(**kwargs), None
        except Exception as exc:
            return cls(), "Файл настроек повреждён (%s). Загружены значения по умолчанию." % _short(exc)


def _short(exc: Exception) -> str:
    s = str(exc) or exc.__class__.__name__
    return s[:200]


DEFAULT_CONFIG_NAME = "config.json"
DEFAULT_SCHEDULE_NAME = "schedule.json"

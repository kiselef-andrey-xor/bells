# -*- coding: utf-8 -*-
"""Автозапуск при входе в Windows через HKCU\\...\\Run (без прав администратора).

На не-Windows платформах (тесты в Linux) — no-op с записью в лог.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "BellsPlayer"


def _exe_path_for_autostart() -> str:
    """Путь, прописываемый в автозапуск (exe или python-скрипт при разработке)."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve())
    # src/bellsplayer/autostart.py -> src/main.py (два уровня вверх,
    # не три: три — это уже корень проекта, где main.py нет)
    main = Path(__file__).resolve().parent.parent / "main.py"
    if not main.is_file():  # защита от refactor-переездов
        main = Path(__file__).resolve().parent.parent.parent / "main.py"
    return '"%s"' % sys.executable + ' "%s"' % main


def set_autostart(enable: bool) -> tuple:
    """Включить/выключить автозапуск. Возвращает (ok, error_message)."""
    if sys.platform != "win32":
        log.info(
            "Автозапуск: платформа не Windows (%s) — изменение пропущено", sys.platform
        )
        return True, None
    try:
        import winreg
    except ImportError:
        return False, "Модуль winreg недоступен"
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enable:
                winreg.SetValueEx(
                    key, VALUE_NAME, 0, winreg.REG_SZ, _exe_path_for_autostart()
                )
                log.info("Автозапуск включён: %s", _exe_path_for_autostart())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                    log.info("Автозапуск выключен")
                except FileNotFoundError:
                    pass  # значения и так нет
        return True, None
    except OSError as exc:
        log.error("Ошибка реестра при настройке автозапуска: %s", exc)
        return False, "Не удалось изменить автозапуск: %s" % exc


def autostart_enabled() -> bool:
    """Текущее состояние автозапуска в реестре (для отображения в GUI)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ
        ) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except OSError:
        return False
    except ImportError:
        return False

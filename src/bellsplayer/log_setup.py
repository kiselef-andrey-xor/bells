# -*- coding: utf-8 -*-
"""Логирование с ротацией 5 x 1 МБ (ТЗ 5.7)."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import paths

_FMT = "%(asctime)s [%(levelname)s] %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


def setup_logging() -> Path:
    """Настроить корневой логгер app.log в logs/. Возвращает путь к логу."""
    paths.ensure_dirs()
    log_path = paths.logs_dir() / "app.log"
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    # Не дублируем хендлеры при повторном вызове (тесты)
    has_file = any(
        isinstance(h, RotatingFileHandler) for h in logger.handlers
    )
    if not has_file:
        fh = RotatingFileHandler(
            log_path,
            maxBytes=1_048_576,   # 1 МБ
            backupCount=5,        # итого 5 ротаций + текущий
            encoding="utf-8",
        )
        fh.setFormatter(logging.Formatter(_FMT, _DATEFMT))
        logger.addHandler(fh)
    return log_path

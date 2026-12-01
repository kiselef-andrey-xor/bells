# -*- coding: utf-8 -*-
"""Корневая причина access violation при показе окна — найдена и доказана.

PyQt6 abi3-колёса ДО 6.12.1 собраны против заголовков Python < 3.12.
На Python 3.14+ такие колёса ломают интерпретатор: каждый вызов
метода, возвращающего None, необратимо инкрементирует refcount None
(подтверждено мейнтейнером PyQt, ноябрь 2026). Это проявляется
по-разному — от дрейфа до мгновенного access violation при первом
показе окна (обе машины пользователей: Win10/Py3.15/PyQt6-6.12.0 и
Win11/Py3.14.7/PyQt6-6.8.1, всегда в show()/showNormal(), на
скрытом окне в трее программа жила). 6.12.1 (2026-11-14) — первый
релиз, собранный против заголовков 3.14: drift=0 на 3.12/3.14/3.15.

Этот тест — барьер: сборка невозможна со сломанным колесом.
Отдельно от GUI-тестов, т.к. требует QApplication.
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import PYQT_VERSION_STR
from PyQt6.QtWidgets import QApplication, QWidget

_qapp = QApplication.instance() or QApplication([])


def test_pyqt6_wheel_healthy_refcount():
    """Здоровое колесо не меняет refcount None при None-возвратах.

    Сломанное (до-3.12 заголовки) даёт +1 на каждый вызов — на
    Python 3.14+ это коррупция интерпретатора и AV при показе окна.
    """
    w = QWidget()
    before = sys.getrefcount(None)
    for _ in range(2000):
        w.setWindowTitle("probe")
    drift = sys.getrefcount(None) - before
    assert drift == 0, (
        "PyQt6 %s дрейфует refcount None (%d за 2000 вызовов) — колесо "
        "собрано со старыми заголовками и на Python 3.14+ приведёт к "
        "access violation при показе окна. Нужен PyQt6>=6.12.1."
        % (PYQT_VERSION_STR, drift)
    )


def test_pyqt6_version_pinned():
    """Пин 6.12.1: первый выпуск против заголовков Python 3.14.

    Не строгая проверка на равенство (вендор может поставить новее),
    но ниже 6.12.1 опускаться нельзя.
    """
    major, minor, patch = (int(x) for x in PYQT_VERSION_STR.split(".")[:3])
    assert (major, minor, patch) >= (6, 12, 1), (
        "PyQt6 %s < 6.12.1: колёса до 6.12.1 сломаны на Python 3.14+ "
        "(access violation при показе окна)" % PYQT_VERSION_STR
    )

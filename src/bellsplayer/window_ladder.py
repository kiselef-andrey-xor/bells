# -*- coding: utf-8 -*-
"""Диагностическая «лесенка» показа окна: 7 стадий, каждая добавляет
ровно один компонент (состав — в STAGES).

Зачем: access violation при показе окна воспроизводится на машинах
заказчика, но не в чистом окружении (чистое окно Qt живо, все тесты
зелёные). Лесенка изолирует компонент, который роняет процесс:
виновник — то, что добавила ПЕРВАЯ упавшая стадия.

Запуск (одна стадия — один процесс, чтобы нативное падение одной
стадии не влияло на следующие; diag.bat перебирает 1..7 и ловит
код возврата Windows):

    python src\\main.py --window-stage 3 --diag-seconds 3
    BellsPlayer.exe --window-stage 5

Здесь же живёт log_loaded_vlc_modules() — перечисление модулей
процесса перед показом окна. Функция перенесена из src/main.py,
чтобы стадия 7 могла исполнить точный прод-путь (psapi-перечисление
непосредственно перед win.show()).
"""
from __future__ import annotations

import os
import sys
from typing import List, Optional, Tuple

# (номер, описание). Порядок = порядок накопления компонентов.
STAGES: List[Tuple[int, str]] = [
    (1, "QApplication: только цикл событий, без окон"),
    (2, "+ DPI-политика PassThrough; пустое окно QWidget"),
    (3, "+ программная иконка колокола (QPainter, градиент)"),
    (4, "+ иконка в трее (QSystemTrayIcon + меню)"),
    (5, "+ полное главное окно БЕЗ трея (таблица, вкладки, таймеры)"),
    (6, "+ полное главное окно С треем (как в проде)"),
    (7, "+ перечисление модулей процесса (psapi) до показа: точный "
        "прод-путь"),
    # --- шрифтовая серия (стадии 8-15): после того как стадии 1-4
    # прошли, а 5+ падают, виновник — первый рендер ТЕКСТА полным
    # окном (DirectWrite-бэкенд Qt 6.10+). Стадии сужают компонент
    # и одновременно проверяют обходные пути.
    (8, "шрифт: QFontMetrics английского текста, без окна"),
    (9, "шрифт: QFontMetrics русского текста, без окна"),
    (10, "шрифт: QFontMetrics цифр и спецсимволов (статус-строка)"),
    (11, "виджет: QLabel с русским текстом + QSS font-size (как lbl_next)"),
    (12, "виджет: QTabWidget с тремя русскими вкладками"),
    (13, "виджет: QTableView + модель расписания (русские заголовки)"),
    (14, "ФИКС-КАНДИДАТ: GDI-шрифтовой бэкенд вместо DirectWrite "
         "(QT_ENABLE_GDI_FONT_BACKEND=1), полное окно без трея"),
    (15, "ФИКС-КАНДИДАТ: шрифт приложения Arial (DirectWrite, но без "
         "системных Segoe), полное окно без трея"),
]


def parse_diag_args(argv: List[str]) -> Optional[Tuple[int, int]]:
    """Вытащить --window-stage N [--diag-seconds S] из argv.

    Возвращает (стадия, секунды) или None, если флага нет.
    Некорректное значение стадии — SystemExit с понятным сообщением.
    """
    stage: Optional[int] = None
    seconds = 3
    args = list(argv)
    i = 0
    while i < len(args):
        a = args[i]

        def _int(val, what):
            try:
                return int(val)
            except (TypeError, ValueError):
                raise SystemExit("--window-stage/%s: ожидалось число, "
                                 "получено %r" % (what, val))

        if a == "--window-stage":
            i += 1
            if i >= len(args):
                raise SystemExit("--window-stage: пропущено значение")
            stage = _int(args[i], "стадия")
        elif a.startswith("--window-stage="):
            stage = _int(a.split("=", 1)[1], "стадия")
        elif a == "--diag-seconds":
            i += 1
            if i >= len(args):
                raise SystemExit("--diag-seconds: пропущено значение")
            seconds = _int(args[i], "секунды")
        elif a.startswith("--diag-seconds="):
            seconds = _int(a.split("=", 1)[1], "секунды")
        i += 1
    if stage is None:
        return None
    if not 1 <= stage <= len(STAGES):
        raise SystemExit("--window-stage: ожидалось 1..%d, получено %d"
                         % (len(STAGES), stage))
    return stage, max(0, min(60, seconds))


def log_loaded_vlc_modules() -> None:
    """Диагностика: загружена ли libvlc в процесс ДО показа окна.

    Отложенная инициализация имеет смысл, только если до win.show()
    НИЧТО не загрузило libvlc.dll. Прямо перед показом окна перечисляем
    модули процесса (psapi) и пишем в лог VLC-модули. Если следующий
    крах случится при «нет» в этой строке — VLC ни при чём, и искать
    надо в связке Python/Qt/PyInstaller на конкретной машине.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import ctypes.wintypes as wt

        psapi = ctypes.WinDLL("psapi")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wt.HANDLE
        psapi.EnumProcessModules.argtypes = [
            wt.HANDLE, ctypes.POINTER(wt.HMODULE), wt.DWORD,
            ctypes.POINTER(wt.DWORD),
        ]
        psapi.GetModuleFileNameExW.argtypes = [
            wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD,
        ]
        hproc = kernel32.GetCurrentProcess()
        hmods = (wt.HMODULE * 1024)()
        needed = wt.DWORD(0)
        if not psapi.EnumProcessModules(
            hproc, hmods, ctypes.sizeof(hmods), ctypes.byref(needed)
        ):
            return
        count = min(needed.value // ctypes.sizeof(wt.HMODULE), 1024)
        vlc_mods = []
        for i in range(count):
            buf = ctypes.create_unicode_buffer(1024)
            if psapi.GetModuleFileNameExW(hproc, hmods[i], buf, 1024):
                if "vlc" in buf.value.lower():
                    vlc_mods.append(buf.value)
        import logging

        logging.getLogger(__name__).info(
            "Модули VLC в процессе до показа окна: %s (всего модулей %d)",
            "; ".join(vlc_mods) if vlc_mods else "нет",
            count,
        )
    except Exception:
        pass  # диагностика не должна мешать запуску


def run_stage(stage: int, seconds: float = 3.0) -> int:
    """Исполнить одну стадию лесенки. Возвращает код возврата (0 = ок).

    Нативное падение (access violation) сюда не доходит: процесс
    умирает целиком, и diag.bat видит ненулевой код возврата Windows
    (например -1073741819 = 0xC0000005).
    """
    if not 1 <= stage <= len(STAGES):
        raise SystemExit("stage must be 1..%d" % len(STAGES))
    print("[ladder] стадия %d/%d: %s"
          % (stage, len(STAGES), STAGES[stage - 1][1]), flush=True)

    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtWidgets import QApplication, QWidget

    if stage >= 2:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    # Фикс-кандидат стадии 14: GDI-шрифтовой бэкенд. Переменная
    # читается при инициализации шрифтовой подсистемы Qt, поэтому
    # выставляем её ДО создания QApplication (документация Qt:
    # QT_ENABLE_GDI_FONT_BACKEND, Windows, Qt 6.10+).
    if stage == 14:
        os.environ["QT_ENABLE_GDI_FONT_BACKEND"] = "1"

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("BellsPlayer-ladder")
    app.setQuitOnLastWindowClosed(True)

    # Фикс-кандидат стадии 15: явный безопасный шрифт приложения.
    # setFont действует только на виджеты, созданные ПОСЛЕ него.
    if stage == 15:
        from PyQt6.QtGui import QFont

        app.setFont(QFont("Arial", 10))

    win = None

    # Стадии 8-10: чистые шрифтовые пробы — QFontMetrics по тексту
    # без создания окна. Каждая проба завершает шрифтовой движок
    # (DirectWrite) полным циклом: подбор лица → измерение → глифы.
    if 8 <= stage <= 10:
        from PyQt6.QtGui import QFont, QFontMetrics

        samples = {
            8: "BellsPlayer 123 Test Label",
            9: "Следующий звонок: Пн 08:30 (через 2 ч 05 мин)",
            10: "0123456789 — «»… № ± × ÷ ☎ ⏰",
        }[stage]
        for family in ("Segoe UI", "Arial", "MS Shell Dlg 2"):
            f = QFont(family, 10)
            fm = QFontMetrics(f)
            _ = (fm.horizontalAdvance(samples),
                 fm.height(), fm.ascent(),
                 fm.boundingRect(samples).width())

    # Стадии 11-13: один виджет с русским текстом, как в полном окне.
    if 11 <= stage <= 13:
        from PyQt6.QtWidgets import QVBoxLayout

        win = QWidget()
        win.resize(500, 360)
        win.setWindowTitle("BellsPlayer — лесенка, стадия %d" % stage)
        lay = QVBoxLayout(win) if stage >= 12 else None
        if stage == 11:
            from PyQt6.QtWidgets import QLabel

            lbl = QLabel("Следующий звонок: Пн 08:30 (через 2 ч 05 мин)")
            lbl.setStyleSheet("font-size: 14px;")  # QSS как у lbl_next
            lay_w = QVBoxLayout(win)
            lay_w.addWidget(lbl)
        elif stage == 12:
            from PyQt6.QtWidgets import QTabWidget

            tabs = QTabWidget(win)
            tabs.addTab(QWidget(), "Расписание")
            tabs.addTab(QWidget(), "Настройки")
            tabs.addTab(QWidget(), "О программе")
            lay.addWidget(tabs)
        else:  # 13
            from bellsplayer.schedule_model import Schedule
            from bellsplayer.ui.main_window import ScheduleTableModel
            from PyQt6.QtWidgets import QTableView

            table = QTableView(win)
            model = ScheduleTableModel(win)
            model.set_entries(Schedule().entries)  # пустое расписание:
            # заголовки и разметка те же, что в проде, но без чтения
            # данных пользователя
            table.setModel(model)
            lay.addWidget(table)

    # Стадии 2-4: простое окно (2 — голое, 3+ — с иконкой колокола).
    # Стадии 5-7 создают вместо него полное главное окно (у него своя
    # иконка ставится в MainWindow.__init__), поэтому QWidget здесь
    # нужен только для 2-4.
    if 2 <= stage <= 4:
        win = QWidget()
        win.resize(420, 300)
        win.setWindowTitle("BellsPlayer — лесенка, стадия %d" % stage)
        if stage >= 3:
            from bellsplayer.ui.icons import bell_icon

            win.setWindowIcon(bell_icon(False))

    tray = None

    # Стадия 4: трей с меню (иконка рисуется тем же QPainter-кодом).
    # Только стадия 4: стадии 5+ тестируют полное окно, и трей там
    # свой (5 — без трея, 6+ — с треем), посторонний трей стадии 4
    # смешивал бы результаты.
    if stage == 4:
        from PyQt6.QtGui import QAction
        from PyQt6.QtWidgets import QMenu, QSystemTrayIcon
        from bellsplayer.ui.icons import bell_icon

        tray = QSystemTrayIcon(bell_icon(False), None)
        menu = QMenu()
        menu.addAction(QAction("Тест", tray))
        tray.setContextMenu(menu)
        tray.setToolTip("BellsPlayer — лесенка, стадия %d" % stage)
        tray.show()

    # Стадии 5-7 и 14-15: полное главное окно (5 — БЕЗ трея, 6+ — как
    # в проде; 14-15 — то же окно с шрифтовым обходом: полный путь
    # проверки фикс-кандидата). Стадии 8-13 обходятся без него.
    if stage in (5, 6, 7, 14, 15):
        from bellsplayer import paths
        from bellsplayer.audio.fallback_player import FallbackPlayer
        from bellsplayer.config import AppConfig
        from bellsplayer.ringer import RingerController
        from bellsplayer.schedule_model import Schedule
        from bellsplayer.ui.main_window import MainWindow

        cfg = AppConfig()
        sched = Schedule()
        ringer = RingerController(
            config=cfg,
            schedule=sched,
            player=FallbackPlayer("лесенка: VLC отключён (диагностика)"),
        )
        win = MainWindow(
            config=cfg,
            schedule=sched,
            ringer=ringer,
            config_path=paths.data_file("config.json"),
            schedule_path=paths.data_file("schedule.json"),
            start_minimized=False,
            build_tray=(stage in (6, 7)),
        )

    if stage == 7:
        # Точный прод-путь: непосредственно перед показом окна.
        log_loaded_vlc_modules()

    if win is not None:
        win.show()

    QTimer.singleShot(max(0, int(seconds * 1000)), app.quit)
    rc = app.exec()
    print("[ladder] стадия %d: завершено, код %s" % (stage, rc), flush=True)
    return rc

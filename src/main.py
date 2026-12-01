# -*- coding: utf-8 -*-
"""Точка входа BellsPlayer.

Порядок запуска:
1. логирование;
2. single-instance (если не разрешено несколько экземпляров);
3. загрузка config.json / schedule.json (дефолты при повреждении);
4. контроллер, главное окно, трей, restore Mute (пока с запасным
   плеером без звука);
5. показ окна, затем ОТЛОЖЕННАЯ инициализация VLC: окно появляется
   быстрее, а плеер подменяется «на лету». (Исторически отложенный
   старт вводился как защита от access violation при показе окна —
   причина тогда не была известна; теперь доказано, что виноваты
   PyQt6-колёса до 6.12.1 на Python 3.14+, см.
   tests/test_pyqt_wheel.py.) Флаг --no-vlc отключает VLC вовсе.

Диагностика: --window-stage N [--diag-seconds S] запускает «лесенку»
показа окна (bellsplayer.window_ladder) — по одной добавке за запуск;
используется diag.bat для поиска стадии, роняющей процесс на машине,
где обычный запуск падает (access violation при показе окна).
"""
from __future__ import annotations

import faulthandler
import os
import sys
import time


def _crash_log_path():
    """Путь logs/crash.log, вычисляемый БЕЗ импорта пакета bellsplayer.

    Нужно на случай, если падение случится ещё на импортах —
    bellsplayer.* может быть недоступен, а путь к логу нужен раньше всех.
    """
    try:
        if getattr(sys, "frozen", False):  # PyInstaller --onedir
            base = os.path.dirname(os.path.abspath(sys.executable))
        else:  # исходники: src/main.py -> корень проекта
            base = os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))
            )
        logs = os.path.join(base, "logs")
        os.makedirs(logs, exist_ok=True)
        return os.path.join(logs, "crash.log")
    except Exception:
        return None


def _bootstrap_crash_logging() -> None:
    """Включить как можно раньше: нативные падения — в logs/crash.log.

    Сбой уровня DLL (access violation в libvlc/Qt) не оставляет записей
    в app.log и проходит мимо sys.excepthook: процесс просто исчезает
    (симптом: «трей появился и пропал, лог пуст»). faulthandler —
    единственный способ узнать причину такого падения.
    """
    p = _crash_log_path()
    if p is None:
        return
    try:
        f = open(p, "a", encoding="utf-8")
        f.write("\n=== process start: %s ===\n" % sys.argv[0])
        f.flush()
        # Файл должен жить пока жив процесс — держим открытый дескриптор
        faulthandler.enable(f, all_threads=True)
    except Exception:
        pass  # лучше работать без crash-лога, чем не запуститься


def _log_environment() -> None:
    """Записать в лог версии Python/Qt/PyQt/ОС — для диагностики на машине
    пользователя (крахи часто зависят от конкретной комбинации версий).

    ВАЖНО: здесь НЕЛЬЗЯ делать import vlc — python-vlc грузит libvlc.dll
    через ctypes уже в момент импорта. Эта строка лога однажды сама
    загружала libvlc до создания окна, из-за чего access violation
    в win.show() оставался даже с флагом --no-vlc (лог на машине
    пользователя показал libvlc 3.0.24 в запусках с --no-vlc).
    Версию VLC в лог пишет сам VlcPlayer — после отложенной инициализации.
    """
    import logging
    import platform

    msg = ["Окружение: Python %s" % platform.python_version()]
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

        msg.append("PyQt6 %s, Qt %s" % (PYQT_VERSION_STR, QT_VERSION_STR))
    except Exception:
        msg.append("PyQt6 недоступен")
    msg.append("ОС: %s" % platform.platform())
    logging.getLogger(__name__).info(" | ".join(msg))


def main() -> int:
    # Диагностическая лесенка показа окна (--window-stage): срабатывает
    # ДО single-instance и настройки логов, чтобы ничего не мешало
    # диагностике (второй экземпляр не блокируется, данные не пишутся).
    from bellsplayer.window_ladder import parse_diag_args, run_stage

    diag = parse_diag_args(sys.argv)
    if diag is not None:
        stage, seconds = diag
        # Нативное падение внутри Windows-колбэка (0xC000041D) не
        # проходит через sys.excepthook — включаем faulthandler и в
        # диагностической ветке, чтобы crash.log получил стек стадии.
        import logging

        logging.basicConfig(level=logging.INFO)
        _bootstrap_crash_logging()
        return run_stage(stage, seconds)

    from bellsplayer import paths
    from bellsplayer.log_setup import setup_logging
    import logging

    log = setup_logging()
    logging.getLogger(__name__).info("=== Старт BellsPlayer ===")
    _stage = logging.getLogger("bellsplayer.startup")

    def stage(msg: str) -> None:
        """Отметить этап запуска: если процесс умрёт — в app.log будет
        виден последний завершённый этап, а crash.log назовёт причину."""
        _stage.info("Запуск: %s", msg)

    stage("логирование настроено")

    from bellsplayer.config import (
        AppConfig, DEFAULT_CONFIG_NAME, DEFAULT_SCHEDULE_NAME,
    )
    from bellsplayer.schedule_model import Schedule

    config_path = paths.data_file(DEFAULT_CONFIG_NAME)
    schedule_path = paths.data_file(DEFAULT_SCHEDULE_NAME)
    config, cfg_warn = AppConfig.load(config_path)
    schedule, sched_warn = Schedule.load(schedule_path)
    stage("конфигурация и расписание загружены")

    # ------------------------------------------------ single instance
    from bellsplayer.single_instance import SingleInstanceGuard

    guard = SingleInstanceGuard(enabled=not config.allow_multiple_instances)
    if not guard.acquire():
        logging.getLogger(__name__).info(
            "Второй экземпляр: завершение (первый уже работает)"
        )
        return 0
    stage("single-instance проверен")

    # ------------------------------------------------------------ GUI
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from PyQt6.QtCore import Qt, QTimer

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    stage("импорт Qt выполнен")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("BellsPlayer")
    _log_environment()

    # Глобальный перехват необработанных исключений: пишем в лог
    # и показываем уведомление вместо тихого падения GUI.
    _logger = logging.getLogger(__name__)

    def _excepthook(kind, value, tb):
        import traceback

        _logger.error(
            "Непредвиденная ошибка: %s",
            "".join(traceback.format_exception(kind, value, tb)),
        )
        try:
            QMessageBox.warning(
                None, "BellsPlayer",
                "Произошла непредвиденная ошибка. Программа продолжает "
                "работать; подробности записаны в logs/app.log.",
            )
        except Exception:
            pass  # GUI уже недоступен — лог выше уже сохранил причину

    sys.excepthook = _excepthook

    from bellsplayer.ui.icons import app_icon
    app.setWindowIcon(app_icon())
    stage("QApplication создан")

    # ------------------------------------------------------------ плеер
    from bellsplayer.audio.fallback_player import FallbackPlayer
    from bellsplayer.ringer import RingerController

    # ВАЖНО: libvlc НЕ загружаем до создания окна. На части машин
    # пачка DLL, которую тянет за собой libvlc, конфликтует с
    # созданием первого окна Qt — access violation прямо в
    # win.show(). Поэтому контроллер стартует с запасным плеером
    # (без звука), а настоящий VLC инициализируется ОТЛОЖЕННО,
    # когда окно уже создано и показано: _init_player_later().
    # Бонус: окно появляется на ~2 с быстрее (VLC-инициализация
    # съедала заметное время до показа окна).
    no_vlc = "--no-vlc" in sys.argv
    player = FallbackPlayer(
        "VLC ещё не инициализирован" if not no_vlc else
        "VLC отключён флагом --no-vlc (диагностический режим)"
    )
    if no_vlc:
        logging.getLogger(__name__).warning(
            "Диагностический режим: VLC отключён флагом --no-vlc"
        )

    ringer = RingerController(
        config=config,
        schedule=schedule,
        player=player,
        notify=None,          # назначит MainWindow
        config_path=config_path,
    )
    stage("контроллер звонков создан")

    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=config,
        schedule=schedule,
        ringer=ringer,
        config_path=config_path,
        schedule_path=schedule_path,
        start_minimized=config.start_minimized,
    )
    stage("главное окно создано")

    # Предупреждения — после создания окна (повреждённые файлы)
    if cfg_warn or sched_warn:
        QMessageBox.warning(
            None, "BellsPlayer", "\n\n".join(m for m in (cfg_warn, sched_warn) if m)
        )

    def _init_player_later() -> None:
        """Инициализация VLC ПОСЛЕ создания и показа окна.

        Пока VLC поднимается, работает запасной плеер: попытка
        воспроизведения даст понятное предупреждение, а не тишину.
        По готовности плеер подменяется «на лету» (ringer.set_player),
        окно при этом уже существует — то самое условие, при котором
        связка Qt + libvlc стабильна.
        """
        if no_vlc:
            stage("VLC пропущен (--no-vlc)")
            return
        try:
            stage("инициализация VLC (отложенная)...")
            from bellsplayer.audio.vlc_player import VlcPlayer

            vlc_player = VlcPlayer()
        except Exception as exc:
            logging.getLogger(__name__).exception("VLC недоступен")
            win.show_vlc_warning(str(exc))
            return
        ringer.set_player(vlc_player)
        stage("VLC инициализирован, плеер подключён")

    ringer.restore_mute_state()
    from bellsplayer.window_ladder import log_loaded_vlc_modules

    log_loaded_vlc_modules()

    # ------------------------------------------------ crash-лесенка показа
    # Если прошлый запуск умер при показе окна — не рискуем снова:
    # стартуем в трее. Звонки работают без окна; открыть его можно
    # кликом по иконке. Пометка живёт 1 день (после чего считаем, что
    # окружение могло измениться, и пробуем показать окно снова).
    show_marker = paths.data_file(".show-attempted")
    prev_show_crashed = False
    try:
        prev_show_crashed = (
            show_marker.exists()
            and time.time() - show_marker.stat().st_mtime < 86400
        )
    except OSError:
        prev_show_crashed = False
    if prev_show_crashed:
        logging.getLogger(__name__).warning(
            "Прошлый запуск упал при показе окна — стартуем свёрнутым "
            "в трей (окно откроется по клику на иконку)"
        )
    else:
        try:
            show_marker.parent.mkdir(parents=True, exist_ok=True)
            show_marker.write_text(str(time.time()), encoding="ascii")
        except OSError:
            pass  # маркер не критичен

    if not config.start_minimized and not prev_show_crashed:
        win.show()
    stage("окно показано, входим в цикл событий")

    # Активация вторым экземпляром: опрос файлового маркера
    # (nativeEvent больше не используется — см. MainWindow.nativeEvent)
    win._start_activate_polling()

    # Отложенный старт VLC: даём окну отрисоваться и активироваться
    # (~200 мс) — и только затем в процесс грузится libvlc.
    QTimer.singleShot(200, _init_player_later)

    logging.getLogger(__name__).info(
        "Запущено: расписание %d строк, режим %s",
        len(schedule.entries), config.schedule_mode,
    )

    rc = app.exec()

    ringer.shutdown()
    guard.release()
    # Штатный выход: снимаем пометку «упал при показе» — следующий
    # запуск снова попробует показать окно (лесенка не застревает)
    try:
        if show_marker.exists():
            show_marker.unlink()
    except OSError:
        pass
    logging.getLogger(__name__).info("=== Выход (код %s) ===", rc)
    return rc


if __name__ == "__main__":
    _bootstrap_crash_logging()
    _rc = 0
    try:
        _rc = main()
    except SystemExit:
        raise
    except BaseException:
        # windowed-режим PyInstaller (console=False): stderr не существует,
        # неперехваченное исключение исчезает бесследно. Сохраняем его сами.
        import traceback

        try:
            base = os.path.dirname(os.path.abspath(
                sys.executable if getattr(sys, "frozen", False) else __file__
            ))
            if not getattr(sys, "frozen", False):
                base = os.path.dirname(base)  # src/ -> корень
            with open(
                os.path.join(base, "logs", "crash.log"), "a", encoding="utf-8"
            ) as f:
                f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
    sys.exit(_rc)

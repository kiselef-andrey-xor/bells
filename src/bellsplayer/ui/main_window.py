# -*- coding: utf-8 -*-
"""Главное окно BellsPlayer.

Верхняя панель: Mute, следующий звонок, индикатор недели.
Вкладки: Расписание / Настройки / О программе.
Трей: меню (Открыть, Mute, Играть сейчас, Выход); закрытие окна =
сворачивание в трей.
"""
from __future__ import annotations

import logging
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import (
    QAbstractTableModel, Q_ARG, QMetaObject, QModelIndex, QUrl, Qt, QTimer,
    pyqtSlot,
)
from PyQt6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon, QShowEvent
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
    QMenu, QMessageBox, QPushButton, QSpinBox, QStackedWidget, QTableView,
    QTabWidget, QToolButton, QVBoxLayout, QWidget, QSystemTrayIcon,
)

from .. import paths
from ..config import AppConfig
from ..ringer import RingerController
from ..schedule_model import (
    CSV_HEADER, Schedule, ScheduleEntry, TYPE_BREAK, TYPE_LESSON,
    export_csv, parse_csv_file,
)
from ..week_parity import DAY_FULL, DAY_SHORT, week_label, week_number
from .icons import bell_icon

log = logging.getLogger(__name__)


# ================================================================= model
class ScheduleTableModel(QAbstractTableModel):
    """Таблица расписания одной недели (Неделя 1 или Неделя 2)."""

    COL_DAY, COL_TIME, COL_TYPE, COL_MUSICAL, COL_ENABLED, COL_COMMENT = range(6)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: List[ScheduleEntry] = []

    # Qt overrides -----------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return len(CSV_HEADER)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return CSV_HEADER[section]
        return section + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        e = self.entries[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole or role == Qt.ItemDataRole.EditRole:
            if col == self.COL_DAY:
                return DAY_SHORT[e.day]
            if col == self.COL_TIME:
                return e.time
            if col == self.COL_TYPE:
                return e.type
            if col == self.COL_MUSICAL:
                return "да" if e.musical else "нет"
            if col == self.COL_ENABLED:
                return "да" if e.enabled else "нет"
            if col == self.COL_COMMENT:
                return e.comment
        elif role == Qt.ItemDataRole.CheckStateRole and col in (
            self.COL_MUSICAL, self.COL_ENABLED
        ):
            on = e.musical if col == self.COL_MUSICAL else e.enabled
            return Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        elif role == Qt.ItemDataRole.TextAlignmentRole and col in (
            self.COL_DAY, self.COL_TIME, self.COL_TYPE, self.COL_MUSICAL, self.COL_ENABLED
        ):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() in (self.COL_MUSICAL, self.COL_ENABLED):
            f |= Qt.ItemFlag.ItemIsUserCheckable
        else:
            f |= Qt.ItemFlag.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        e = self.entries[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.CheckStateRole and col in (
            self.COL_MUSICAL, self.COL_ENABLED
        ):
            on = value == Qt.CheckState.Checked
            if col == self.COL_MUSICAL:
                e.musical = on
            else:
                e.enabled = on
            self.dataChanged.emit(index, index)
            return True
        if role == Qt.ItemDataRole.EditRole:
            try:
                if col == self.COL_DAY:
                    from ..week_parity import DAY_TO_NUM
                    d = DAY_TO_NUM.get(str(value).strip().lower())
                    if d is None:
                        return False
                    e.day = d
                elif col == self.COL_TIME:
                    from ..schedule_model import normalize_time
                    e.time = normalize_time(str(value))
                elif col == self.COL_TYPE:
                    v = str(value).strip().lower()
                    e.type = TYPE_BREAK if v.startswith("пер") else TYPE_LESSON
                elif col == self.COL_COMMENT:
                    e.comment = str(value)
                else:
                    return False
            except ValueError as exc:
                QMessageBox.warning(
                    self.parent() or None, "BellsPlayer", str(exc)
                )
                return False
            self.dataChanged.emit(index, index)
            return True
        return False

    # работа со строками ------------------------------------------------
    def set_entries(self, entries: List[ScheduleEntry]) -> None:
        self.beginResetModel()
        self.entries = list(entries)
        self.endResetModel()

    def add_row(self, default_week: int = 1) -> ScheduleEntry:
        row = len(self.entries)
        e = ScheduleEntry(week=default_week, day=1, time="08:00")
        self.beginInsertRows(QModelIndex(), row, row)
        self.entries.append(e)
        self.endInsertRows()
        return e

    current_week: int = 1

    def remove_rows(self, rows: List[int]) -> List[ScheduleEntry]:
        """Удалить строки; возвращает удалённые записи (для синхронизации)."""
        removed = []
        for r in sorted(set(rows), reverse=True):
            if 0 <= r < len(self.entries):
                removed.append(self.entries[r])
                self.beginRemoveRows(QModelIndex(), r, r)
                self.entries.pop(r)
                self.endRemoveRows()
        return removed

    def entry_at(self, row: int) -> Optional[ScheduleEntry]:
        if 0 <= row < len(self.entries):
            return self.entries[row]
        return None


# ================================================================== окно
class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, schedule: Schedule,
                 ringer: RingerController, config_path: Path,
                 schedule_path: Path, start_minimized: bool = False,
                 build_tray: bool = True):
        super().__init__()
        self.config = config
        self.schedule = schedule
        self.ringer = ringer
        self.config_path = config_path
        self.schedule_path = schedule_path
        self._suppress_apply = False

        self.setWindowTitle("BellsPlayer — школьные звонки")
        self.setWindowIcon(bell_icon(False))
        self.resize(900, 640)

        self._build_ui()
        # Трей опционален: диагностическая лесенка показа окна
        # (bellsplayer.window_ladder, стадия 5) поднимает окно без
        # трея, чтобы разделить «падает окно» и «падает трей».
        self.tray_icon = None
        self.act_mute = None  # создаётся вместе с треем (см. _build_tray)
        if build_tray:
            self._build_tray()
        self._connect_ringer()

        # Таймер опроса планировщика (~50 мс; точность звонка ±1 с)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(50)

        # Таймер обновления статуса (раз в секунду)
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self._update_status)
        self.status_timer.start(1000)

        self._update_status()
        if start_minimized:
            self.hide()

    # ------------------------------------------------------------ построение
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # ---- верхняя панель
        top = QHBoxLayout()
        self.btn_mute = QPushButton("Mute")
        self.btn_mute.setCheckable(True)
        self.btn_mute.setToolTip(
            "Пока Mute включён, звонки и музыкальные перемены не запускаются.\n"
            "Автоснятие — через 12 часов (настраивается)."
        )
        self.btn_mute.clicked.connect(self._toggle_mute)
        top.addWidget(self.btn_mute)

        self.lbl_next = QLabel("Следующий звонок: —")
        self.lbl_next.setStyleSheet("font-size: 14px;")
        top.addWidget(self.lbl_next, stretch=1)

        self.lbl_week = QLabel("")
        self.lbl_week.setStyleSheet("font-size: 14px; color: #555;")
        top.addWidget(self.lbl_week)

        root.addLayout(top)

        # ---- вкладки
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_schedule_tab(), "Расписание")
        self.tabs.addTab(self._build_settings_tab(), "Настройки")
        self.tabs.addTab(self._build_about_tab(), "О программе")
        root.addWidget(self.tabs, stretch=1)

    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        # переключатель недели
        week_row = QHBoxLayout()
        week_row.addWidget(QLabel("Показать:"))
        self.combo_week = QComboBox()
        self.combo_week.addItem("Неделя 1", 1)
        self.combo_week.addItem("Неделя 2", 2)
        self.combo_week.currentIndexChanged.connect(self._week_changed)
        week_row.addWidget(self.combo_week)
        self.lbl_week_hint = QLabel("")
        self.lbl_week_hint.setStyleSheet("color: #777;")
        week_row.addWidget(self.lbl_week_hint, stretch=1)
        self.lbl_entries_count = QLabel("")
        week_row.addWidget(self.lbl_entries_count)
        v.addLayout(week_row)

        # таблица
        self.model = ScheduleTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.horizontalHeader().setSectionResizeMode(
            self.model.COL_COMMENT, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            self.model.COL_DAY, QHeaderView.ResizeMode.ResizeToContents
        )
        v.addWidget(self.table, stretch=1)

        # кнопки
        btns = QHBoxLayout()
        b_add = QPushButton("Добавить строку")
        b_add.clicked.connect(self._add_row)
        b_del = QPushButton("Удалить")
        b_del.clicked.connect(self._remove_rows)
        b_copy = QPushButton("Копировать в другую неделю…")
        b_copy.clicked.connect(self._copy_week)
        b_import = QPushButton("Импорт CSV")
        b_import.clicked.connect(self._import_csv)
        b_export = QPushButton("Экспорт CSV")
        b_export.clicked.connect(self._export_csv)
        b_save = QPushButton("Сохранить")
        b_save.setDefault(True)
        b_save.clicked.connect(self._save_schedule)
        for b in (b_add, b_del, b_copy, b_import, b_export, b_save):
            btns.addWidget(b)
        btns.addStretch(1)
        v.addLayout(btns)

        self._reload_table()
        return w

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)

        # --- Расписание
        g1 = QGroupBox("Расписание")
        f1 = QGridLayout(g1)
        self.rb_weekly = QCheckBox("Двухнедельное расписание (Неделя 1 / Неделя 2)")
        self.rb_weekly.toggled.connect(self._on_settings_changed)
        self.chk_invert = QCheckBox("Инвертировать чётность (Неделя 1 ↔ Неделя 2)")
        self.chk_invert.toggled.connect(self._on_settings_changed)
        f1.addWidget(self.rb_weekly, 0, 0, 1, 2)
        f1.addWidget(self.chk_invert, 1, 0, 1, 2)
        outer.addWidget(g1)

        # --- Мелодии звонков
        g2 = QGroupBox("Мелодии звонков (mp3)")
        f2 = QGridLayout(g2)
        f2.addWidget(QLabel("Папка music/:"), 0, 0)
        self.ed_music = QPushButton("<выбрать>")
        self.ed_music.clicked.connect(lambda: self._pick_dir("music"))
        f2.addWidget(self.ed_music, 0, 1)
        b_test = QPushButton("Проверить звук")
        b_test.clicked.connect(self._test_sound)
        f2.addWidget(b_test, 0, 2)
        outer.addWidget(g2)

        # --- Музыкальные перемены
        g3 = QGroupBox("Музыкальные перемены (необязательно)")
        f3 = QGridLayout(g3)
        self.chk_breaks = QCheckBox("Включить музыкальные перемены")
        self.chk_breaks.toggled.connect(self._on_settings_changed)
        f3.addWidget(self.chk_breaks, 0, 0, 1, 3)
        f3.addWidget(QLabel("Папка music_breaks/:"), 1, 0)
        self.ed_breaks = QPushButton("<выбрать>")
        self.ed_breaks.clicked.connect(lambda: self._pick_dir("breaks"))
        f3.addWidget(self.ed_breaks, 1, 1)
        f3.addWidget(QLabel("Глушить последний трек за N сек до звонка:"), 2, 0)
        self.spin_trim = QSpinBox()
        self.spin_trim.setRange(30, 90)
        self.spin_trim.setSuffix(" с")
        self.spin_trim.valueChanged.connect(self._on_settings_changed)
        f3.addWidget(self.spin_trim, 2, 1)
        outer.addWidget(g3)

        # --- Поведение
        g4 = QGroupBox("Поведение программы")
        f4 = QGridLayout(g4)
        self.chk_autostart = QCheckBox("Автозапуск при входе в Windows")
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)
        self.chk_minimized = QCheckBox("Запускать свёрнутым в трей")
        self.chk_minimized.toggled.connect(self._on_settings_changed)
        self.chk_multi = QCheckBox("Разрешить несколько экземпляров")
        self.chk_multi.toggled.connect(self._on_settings_changed)
        self.chk_mute_keep = QCheckBox("Mute: не отключать автоматически")
        self.chk_mute_keep.toggled.connect(self._on_settings_changed)
        f4.addWidget(self.chk_autostart, 0, 0)
        f4.addWidget(self.chk_minimized, 1, 0)
        f4.addWidget(self.chk_multi, 2, 0)
        f4.addWidget(self.chk_mute_keep, 3, 0)
        outer.addWidget(g4)

        outer.addStretch(1)
        self._load_settings_to_ui()
        return w

    def _build_about_tab(self) -> QWidget:
        from .. import APP_NAME, APP_VERSION

        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        v.setContentsMargins(16, 16, 16, 16)

        title = QLabel("%s %s" % (APP_NAME, APP_VERSION))
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        v.addWidget(title)

        v.addWidget(QLabel(
            "Программа школьных звонков: проигрывает случайную mp3-мелодию "
            "по расписанию.\nПоддерживает недельное и двухнедельное "
            "расписание, режим Mute и музыкальные перемены."
        ))

        log_path = paths.logs_dir() / "app.log"
        v.addWidget(QLabel("Файл лога:"))
        self.lbl_log = QLabel(str(log_path))
        self.lbl_log.setStyleSheet("color: #555;")
        self.lbl_log.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        v.addWidget(self.lbl_log)

        row = QHBoxLayout()
        b_open_log = QPushButton("Открыть папку с логом")
        b_open_log.clicked.connect(self._open_logs_folder)
        b_open_readme = QPushButton("Открыть инструкцию")
        b_open_readme.clicked.connect(self._open_readme)
        row.addWidget(b_open_log)
        row.addWidget(b_open_readme)
        row.addStretch(1)
        v.addLayout(row)

        v.addStretch(1)
        return w

    # ------------------------------------------------------------- трей
    def _build_tray(self) -> None:
        self.tray_icon = QSystemTrayIcon(bell_icon(False), self)
        self.tray_menu = QMenu()
        act_open = QAction("Открыть", self)
        act_open.triggered.connect(self._show_from_tray)
        self.act_mute = QAction("Mute", self)
        self.act_mute.setCheckable(True)
        self.act_mute.triggered.connect(self._toggle_mute)
        self.act_play = QAction("Играть сейчас", self)
        self.act_play.triggered.connect(self._test_sound)
        self.act_stop = QAction("Остановить воспроизведение", self)
        self.act_stop.triggered.connect(self._stop_sound)
        act_quit = QAction("Выход", self)
        act_quit.triggered.connect(self._quit)

        self.tray_menu.addAction(act_open)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(self.act_mute)
        self.tray_menu.addAction(self.act_play)
        self.tray_menu.addAction(self.act_stop)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(act_quit)
        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.setToolTip("BellsPlayer — школьные звонки")

        # Активация по клику — открыть окно
        self.tray_icon.activated.connect(self._tray_activated)
        # Балун-клик — открыть окно
        self.tray_icon.messageClicked.connect(self._show_from_tray)
        self.tray_icon.show()

    def _tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

    # ------------------------------------------------- связь с контроллером
    def _connect_ringer(self) -> None:
        # Контроллер вызывает нас из «своего» потока poll (это GUI-поток),
        # а end_callback VLC приходит из потока VLC — переносим в GUI-поток
        # через invokeMethod (безопасно из любого потока, в отличие от
        # прямого вызова Qt-методов).
        self.ringer.notify = self._notify
        self.ringer.on_state_changed = self._on_ringer_state
        self.attach_player(self.ringer.player)

    def attach_player(self, player) -> None:
        """Привязать плеер к окну (в т.ч. при отложенной замене на VLC).

        end_callback приходит из потока VLC; обёртка _dispatch_track_end
        переносит вызов в GUI-поток. Вызывается и при смене плеера
        «на лету» (ringer.set_player) — из GUI-потока, поэтому
        повторная привязка безопасна.
        """
        if hasattr(player, "end_callback"):
            player.end_callback = self._dispatch_track_end

    def show_vlc_warning(self, reason: str) -> None:
        """Предупреждение «режим без звука» (VLC не поднялся)."""
        QMessageBox.warning(
            self,
            "BellsPlayer — режим без звука",
            "Не удалось инициализировать медиаплеер VLC.\n"
            "Причина: %s\n\n"
            "Проверьте, что папка vlc/ лежит рядом с BellsPlayer.exe "
            "(или VLC установлен в системе).\n"
            "Программа продолжает работу: расписание и настройки "
            "доступны, воспроизведение — нет." % reason,
        )

    def _dispatch_track_end(self, file: str) -> None:
        # Потокобезопасный перенос в GUI-поток
        QMetaObject.invokeMethod(
            self, "_qt_track_end", Qt.ConnectionType.QueuedConnection,
            Q_ARG(str, file),
        )

    @pyqtSlot(str)
    def _qt_track_end(self, file: str) -> None:
        self.ringer.on_track_end(file)

    def _on_ringer_state(self) -> None:
        # состояние плеера изменилось — обновляем только статус
        self._update_status()

    def _notify(self, title: str, message: str, error: bool) -> None:
        if self.tray_icon is None:
            return  # без трея (лесенка диагностики) — только лог
        icon = (
            QSystemTrayIcon.MessageIcon.Critical
            if error
            else QSystemTrayIcon.MessageIcon.Information
        )
        self.tray_icon.showMessage(title, message, icon, 5000)
        if error:
            # Дублируем в лог уже записано; здесь — гарантия «не тихих» ошибок
            pass

    # ------------------------------------------------------------ тики
    def _on_tick(self) -> None:
        self.ringer.poll()

    def _update_status(self) -> None:
        now = datetime.now()
        nxt = self.ringer.next_bell(now)
        if nxt is None:
            self.lbl_next.setText("Следующий звонок: —")
        else:
            dt, e = nxt
            delta = dt - now
            total_min = int(round(delta.total_seconds() / 60))
            if total_min < 1:
                when = "менее минуты"
            elif total_min < 60:
                when = "через %d мин" % total_min
            else:
                hours, rem = divmod(total_min, 60)
                when = "через %d ч %02d мин" % (hours, rem)
            day_name = DAY_SHORT[dt.isoweekday()]
            self.lbl_next.setText(
                "Следующий звонок: %s %s (%s)" % (day_name, e.time, when)
            )
        # Индикатор недели
        if self.config.is_two_weekly:
            self.lbl_week.setText(week_label(now, self.config.invert_parity))
        else:
            self.lbl_week.setText("Недельное расписание")
        # Кнопка Mute
        if self.ringer.muted:
            self.btn_mute.setText("Снять Mute")
            self.btn_mute.setChecked(True)
            if self.ringer.mute_until is not None:
                left = self.ringer.mute_until - now
                secs = max(0, int(left.total_seconds()))
                self.btn_mute.setToolTip(
                    "Mute активен, автоснятие через %d ч %02d мин"
                    % divmod(secs // 60, 60)
                )
            else:
                self.btn_mute.setToolTip("Mute активен, автоснятие отключено")
        else:
            self.btn_mute.setText("Mute")
            self.btn_mute.setChecked(False)
            self.btn_mute.setToolTip(
                "Пока Mute включён, звонки и музыкальные перемены не запускаются"
            )
        if self.act_mute is not None:
            self.act_mute.setChecked(self.ringer.muted)
            self.act_mute.setText("Снять Mute" if self.ringer.muted else "Mute")
        # Иконки
        self.setWindowIcon(bell_icon(self.ringer.muted))
        if self.tray_icon is not None:
            self.tray_icon.setIcon(bell_icon(self.ringer.muted))
            tip = "BellsPlayer — школьные звонки"
            if self.ringer.muted:
                tip += " [MUTE]"
            self.tray_icon.setToolTip(tip)

    # ------------------------------------------------------- обработчики
    def _toggle_mute(self, checked: bool) -> None:
        # checked от кнопки; для действия трея — инвертируем текущее
        if self.act_mute is not None and self.sender() is self.act_mute:
            checked = not self.ringer.muted
        self.ringer.set_muted(checked)
        self._update_status()

    def _test_sound(self) -> None:
        self.ringer.test_sound()

    def _stop_sound(self) -> None:
        self.ringer.stop_playback()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------ расписание
    def _current_week(self) -> int:
        return self.combo_week.currentData() or 1

    def _reload_table(self) -> None:
        week = self._current_week()
        self.model.current_week = week
        if self.config.is_two_weekly:
            entries = [e for e in self.schedule.entries if e.week == week]
            self.lbl_week_hint.setText(
                "Сейчас активна: %s" % week_label(datetime.now(), self.config.invert_parity)
            )
            self.combo_week.setEnabled(True)
        else:
            entries = list(self.schedule.entries)
            self.lbl_week_hint.setText(
                "Недельный режим: строки обеих недель работают одинаково"
            )
            self.combo_week.setEnabled(False)
        self.model.set_entries(entries)
        count = len(entries)
        self.lbl_entries_count.setText("%d строк" % count)
        if count > 20:
            self.lbl_entries_count.setText(
                "%d строк (рекомендуется не более 20 в день)" % count
            )

    def _week_changed(self) -> None:
        self._reload_table()

    def _add_row(self) -> None:
        e = self.model.add_row(default_week=self._current_week())
        self.schedule.entries.append(e)
        self._autosave()
        self._reload_count_label()

    def _remove_rows(self) -> None:
        rows = sorted(
            {i.row() for i in self.table.selectedIndexes()}, reverse=True
        )
        if not rows:
            QMessageBox.information(
                self, "BellsPlayer", "Сначала выберите строки для удаления."
            )
            return
        if QMessageBox.question(
            self, "BellsPlayer", "Удалить выбранные строки (%d)?" % len(rows)
        ) != QMessageBox.StandardButton.Yes:
            return
        removed = self.model.remove_rows(rows)
        for e in removed:
            try:
                self.schedule.entries.remove(e)
            except ValueError:
                pass
        self._autosave()
        self._reload_count_label()

    def _reload_count_label(self) -> None:
        count = len(self.model.entries)
        if count > 20:
            self.lbl_entries_count.setText(
                "%d строк — больше 20, рекомендуется сократить" % count
            )
        else:
            self.lbl_entries_count.setText("%d строк" % count)

    def _copy_week(self) -> None:
        if not self.config.is_two_weekly:
            QMessageBox.information(
                self,
                "BellsPlayer",
                "Копирование между неделями доступно только в двухнедельном "
                "режиме. Включите его в настройках.",
            )
            return
        src = self._current_week()
        dst = 3 - src
        rows = [i.row() for i in self.table.selectedIndexes()]
        entries = (
            [self.model.entry_at(r) for r in rows]
            if rows
            else list(self.model.entries)
        )
        entries = [e for e in entries if e is not None]
        if not entries:
            QMessageBox.information(
                self, "BellsPlayer", "Нет строк для копирования."
            )
            return
        # Удаляем существующие строки недели-приёмника?
        existing = [e for e in self.schedule.entries if e.week == dst]
        if existing and QMessageBox.question(
            self,
            "BellsPlayer",
            "Неделя %d уже содержит %d строк. Удалить их перед копированием?"
            % (dst, len(existing)),
        ) == QMessageBox.StandardButton.Yes:
            self.schedule.entries = [
                e for e in self.schedule.entries if e.week != dst
            ]
        for e in entries:
            import copy as _copy
            ne = _copy.deepcopy(e)
            ne.week = dst
            self.schedule.entries.append(ne)
        self._autosave()
        self._reload_table()
        QMessageBox.information(
            self, "BellsPlayer",
            "Скопировано строк: %d (Неделя %d → Неделя %d)" % (len(entries), src, dst),
        )

    def _import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Импорт CSV", "", "CSV-файлы (*.csv);;Все файлы (*)"
        )
        if not path:
            return
        entries, errors = parse_csv_file(Path(path))
        if errors:
            text = "Ошибки при импорте:\n\n  • " + "\n  • ".join(errors[:15])
            if len(errors) > 15:
                text += "\n  • … и ещё %d" % (len(errors) - 15)
            text += (
                "\n\nБудут импортированы только корректные строки (%d шт.)."
                "\nПродолжить?" % len(entries)
            )
            if QMessageBox.question(self, "Импорт CSV", text) != (
                QMessageBox.StandardButton.Yes
            ):
                return
        if not entries:
            QMessageBox.warning(
                self, "Импорт CSV",
                "В файле не найдено ни одной корректной строки.",
            )
            return
        week = self._current_week() if self.config.is_two_weekly else 1
        for e in entries:
            e.week = week
        # Предупреждение о дублях (не блокирует)
        dups = self.schedule.find_duplicates()
        self.schedule.entries.extend(entries)
        new_dups = self.schedule.find_duplicates()
        if len(new_dups) > len(dups):
            QMessageBox.warning(
                self, "Импорт CSV",
                "Внимание: после импорта появились полные дубли строк "
                "(день+время+тип). Они останутся в расписании — "
                "звонок прозвучит один раз.",
            )
        self._autosave()
        self._reload_table()
        QMessageBox.information(
            self, "Импорт CSV",
            "Импортировано строк: %d%s." % (
                len(entries),
                " (с ошибками: %d)" % len(errors) if errors else "",
            ),
        )

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт CSV", "schedule.csv", "CSV-файлы (*.csv)"
        )
        if not path:
            return
        if self.config.is_two_weekly:
            week = self._current_week()
            entries = [e for e in self.schedule.entries if e.week == week]
        else:
            entries = list(self.schedule.entries)
        if not entries:
            QMessageBox.information(
                self, "Экспорт CSV", "Расписание пусто — экспортировать нечего."
            )
            return
        export_csv(entries, Path(path))
        QMessageBox.information(
            self, "Экспорт CSV",
            "Экспортировано строк: %d\nФайл: %s" % (len(entries), path),
        )

    def _save_schedule(self) -> None:
        self._autosave()
        QMessageBox.information(
            self, "BellsPlayer", "Расписание сохранено: %s" % self.schedule_path
        )

    def _autosave(self) -> None:
        try:
            self.schedule.save(self.schedule_path)
        except Exception as exc:
            QMessageBox.critical(
                self, "BellsPlayer",
                "Не удалось сохранить расписание: %s" % exc,
            )

    # ------------------------------------------------------- настройки
    def _load_settings_to_ui(self) -> None:
        self._suppress_apply = True
        try:
            self.rb_weekly.setChecked(self.config.is_two_weekly)
            self.chk_invert.setChecked(self.config.invert_parity)
            self.ed_music.setText(self._dir_label(self.config.music_path()))
            self.ed_breaks.setText(
                self._dir_label(self.config.music_breaks_path())
            )
            self.chk_breaks.setChecked(self.config.musical_breaks_enabled)
            self.spin_trim.setValue(self.config.trim_before_next_sec)
            self.chk_autostart.setChecked(self.config.autostart)
            self.chk_minimized.setChecked(self.config.start_minimized)
            self.chk_multi.setChecked(self.config.allow_multiple_instances)
            self.chk_mute_keep.setChecked(self.config.mute_no_auto_off)
        finally:
            self._suppress_apply = False

    @staticmethod
    def _dir_label(p) -> str:
        from .. import paths

        base = paths.app_dir()
        try:
            rel = Path(p).resolve().relative_to(base)
            return str(rel)
        except (ValueError, OSError):
            return str(p)

    def _on_settings_changed(self) -> None:
        if self._suppress_apply:
            return
        self.config.schedule_mode = (
            "two_weekly" if self.rb_weekly.isChecked() else "weekly"
        )
        self.config.invert_parity = self.chk_invert.isChecked()
        self.config.musical_breaks_enabled = self.chk_breaks.isChecked()
        self.config.trim_before_next_sec = self.spin_trim.value()
        self.config.start_minimized = self.chk_minimized.isChecked()
        self.config.allow_multiple_instances = self.chk_multi.isChecked()
        self.config.mute_no_auto_off = self.chk_mute_keep.isChecked()
        self._save_config()
        self._reload_table()
        self._update_status()

    def _on_autostart_toggled(self, checked: bool) -> None:
        if self._suppress_apply:
            return
        from .. import autostart as au

        ok, err = au.set_autostart(checked)
        if not ok:
            QMessageBox.warning(self, "BellsPlayer", err)
            self._suppress_apply = True
            self.chk_autostart.setChecked(not checked)
            self._suppress_apply = False
            return
        self.config.autostart = checked
        self._save_config()

    def _pick_dir(self, which: str) -> None:
        start = (
            self.config.music_path()
            if which == "music"
            else self.config.music_breaks_path()
        )
        d = QFileDialog.getExistingDirectory(self, "Выберите папку", str(start))
        if not d:
            return
        if which == "music":
            self.config.music_dir = d
            self.ed_music.setText(self._dir_label(d))
        else:
            self.config.music_breaks_dir = d
            self.ed_breaks.setText(self._dir_label(d))
        self._save_config()

    def _save_config(self) -> None:
        try:
            self.config.save(self.config_path)
        except Exception as exc:
            QMessageBox.critical(
                self, "BellsPlayer", "Не удалось сохранить настройки: %s" % exc
            )

    # ------------------------------------------------------- о программе
    def _open_logs_folder(self) -> None:
        paths.ensure_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.logs_dir())))

    def _open_readme(self) -> None:
        for name in ("Инструкция.pdf", "README.md"):
            p = paths.app_dir() / name
            if p.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
                return
        QMessageBox.information(
            self, "BellsPlayer",
            "Файл инструкции не найден рядом с программой.",
        )

    # --------------------------------------------------- закрытие/выход
    def closeEvent(self, event: QCloseEvent) -> None:
        # Закрытие окна = сворачивание в трей (ТЗ 5.5);
        # при настоящем выходе (_quit) — пропускаем событие дальше.
        if getattr(self, "_quitting", False):
            event.accept()
            return
        event.ignore()
        self.hide()
        if self.tray_icon is not None:
            self.tray_icon.showMessage(
                "BellsPlayer",
                "Программа продолжает работать в трее. Для выхода — "
                "правый клик по иконке → «Выход».",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def nativeEvent(self, eventType, message):
        """Нативный перехват не используется — оставлено как документация.

        Активация вторым экземпляром идёт через файл-маркер
        (single_instance.poll_activate, опрос QTimer'ом ниже).
        Корневая причина старых крахов при показе окна была не здесь,
        а в сломанных PyQt6-колёсах до 6.12.1 на Python 3.14+
        (см. tests/test_pyqt_wheel.py). Нативные сообщения всё равно
        не перехватываем: механизм маркера проще и портабелен.
        """
        return super().nativeEvent(eventType, message)

    def _start_activate_polling(self) -> None:
        """Опрос маркера активации (второй экземпляр просит окно)."""
        from ..single_instance import poll_activate

        self._activate_timer = QTimer(self)
        self._activate_timer.timeout.connect(
            lambda: self._show_from_tray() if poll_activate() else None
        )
        self._activate_timer.start(500)

    def _quit(self) -> None:
        self._quitting = True
        self.ringer.shutdown()
        self.config.start_minimized = self.chk_minimized.isChecked()
        self.config.autostart = self.chk_autostart.isChecked()
        self.config.save(self.config_path)
        if self.tray_icon is not None:
            self.tray_icon.hide()
        self.close()
        QApplication.instance().quit()


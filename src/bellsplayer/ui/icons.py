# -*- coding: utf-8 -*-
"""Иконки BellsPlayer — рисуются программно (QPainter), без файлов.

Это гарантирует работоспособность иконки окна/трея в portable-сборке
на любой машине. Вариант muted — серый колокол с красной чертой.
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QIcon, QPainter, QPainterPath, QPen,
    QPixmap,
)


def _bell_pixmap(muted: bool, size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = size / 100.0  # координатная сетка 100x100

    def x(v): return v * s
    def y(v): return v * s

    if muted:
        body_top, body_bottom = QColor("#9e9e9e"), QColor("#616161")
        accent = QColor("#bdbdbd")
    else:
        body_top, body_bottom = QColor("#ffd54f"), QColor("#c8860a")
        accent = QColor("#ffe082")

    # Корпус колокола
    body = QPainterPath(QPointF(x(50), y(16)))
    body.cubicTo(x(32), y(16), x(27), y(38), x(25), y(56))
    body.cubicTo(x(24), y(65), x(19), y(71), x(12), y(75))
    body.lineTo(x(88), y(75))
    body.cubicTo(x(81), y(71), x(76), y(65), x(75), y(56))
    body.cubicTo(x(73), y(38), x(68), y(16), x(50), y(16))

    grad = QConicalGradient(x(50), y(45), 90)
    grad.setColorAt(0.0, body_top)
    grad.setColorAt(0.5, body_bottom)
    grad.setColorAt(1.0, body_top)
    p.setPen(QPen(QColor("#7a5806"), max(1, int(1.5 * s))))
    p.setBrush(QBrush(grad))
    p.drawPath(body)

    # Основание
    p.setPen(QPen(QColor("#5d4405"), max(1, int(1.2 * s))))
    p.setBrush(QBrush(accent))
    p.drawRoundedRect(QRectF(x(10), y(75), x(80), y(9)), x(4), x(4))

    # Язычок
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#5d4405")))
    p.drawEllipse(QPointF(x(50), y(92)), x(5.5), x(5.5))

    # Дужка сверху
    p.setPen(QPen(QColor("#7a5806"), max(2, int(2.5 * s))))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(x(45), y(6), x(10), y(10)))

    if muted:
        # Красная диагональная черта
        pen = QPen(QColor("#d32f2f"), max(3, int(7 * s)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(x(14), y(14)), QPointF(x(86), y(86)))

    p.end()
    return pm


def bell_icon(muted: bool = False, size: int = 256) -> QIcon:
    return QIcon(_bell_pixmap(muted, size))


def app_icon() -> QIcon:
    return bell_icon(False)

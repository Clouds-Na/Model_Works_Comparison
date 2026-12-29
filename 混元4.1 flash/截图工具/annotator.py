"""全屏标注界面：白色画布 + 顶部工具栏，其余屏幕压暗。"""

from datetime import datetime
from io import BytesIO
import math
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QClipboard, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QFontComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class AnnotationWindow(QWidget):
    """截图后的全屏标注窗口：白画布、黑边框、顶部工具栏，背景压暗。"""

    TOOLBAR_H = 56
    MARGIN = 40
    MAX_UNDO = 30

    def __init__(self, image: Image.Image, virtual_geometry: QRect):
        super().__init__(
            None,
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setGeometry(virtual_geometry)
        self.setCursor(Qt.CrossCursor)

        screen = QApplication.screenAt(virtual_geometry.center()) or QApplication.primaryScreen()
        self._ratio = screen.devicePixelRatio()

        buffer = BytesIO()
        image.save(buffer, format="PNG")
        self._canvas = QImage()
        self._canvas.loadFromData(buffer.getvalue(), "PNG")
        self._canvas = self._canvas.convertToFormat(QImage.Format_ARGB32)
        self._preview = self._canvas.copy()
        self._undo: list[QImage] = []

        self._tool = "arrow"
        self._color = QColor("#e53935")
        self._font = QFont("Microsoft YaHei UI", 18)
        self._drawing = False
        self._start = QPointF()
        self._end = QPointF()
        self._points: list[QPointF] = []

        self._compute_display_rect()
        self._build_toolbar()
        copy_to_clipboard(self._canvas)

    def _compute_display_rect(self) -> None:
        max_w = max(100, self.width() - self.MARGIN * 2)
        max_h = max(100, self.height() - self.TOOLBAR_H - self.MARGIN * 2)
        scale = min(
            max_w / self._canvas.width(),
            max_h / self._canvas.height(),
            1.0 / self._ratio,
        )
        self._display_scale = scale
        w = max(1, round(self._canvas.width() * scale))
        h = max(1, round(self._canvas.height() * scale))
        x = (self.width() - w) // 2
        y = self.TOOLBAR_H + (self.height() - self.TOOLBAR_H - h) // 2
        self._display_rect = QRect(x, y, w, h)

    def _build_toolbar(self) -> None:
        toolbar = QFrame(self)
        toolbar.setGeometry(0, 0, self.width(), self.TOOLBAR_H)
        toolbar.setStyleSheet(
            "QFrame { background: rgba(255, 255, 255, 235); }"
            "QToolButton { padding: 4px 10px; font-size: 14px; border: 1px solid transparent; }"
            "QToolButton:checked { border: 1px solid #2b7de9; background: #e3f0ff; }"
            "QPushButton { padding: 4px 10px; font-size: 14px; }"
        )
        row = QHBoxLayout(toolbar)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(6)

        for label, tool in [("T 文字", "text"), ("A 箭头", "arrow"), ("圆形", "ellipse"),
                            ("矩形", "rect"), ("画笔", "pen")]:
            btn = QToolButton(toolbar)
            btn.setText(label)
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setChecked(tool == self._tool)
            btn.clicked.connect(lambda _checked=False, t=tool: self._set_tool(t))
            row.addWidget(btn)

        self._font_box = QFontComboBox(toolbar)
        self._font_box.setCurrentFont(self._font)
        self._font_box.currentFontChanged.connect(self._on_font_changed)
        row.addWidget(self._font_box)

        self._size_box = QSpinBox(toolbar)
        self._size_box.setRange(8, 96)
        self._size_box.setValue(18)
        self._size_box.valueChanged.connect(self._on_size_changed)
        row.addWidget(self._size_box)

        color_btn = QPushButton("颜色", toolbar)
        color_btn.clicked.connect(self._pick_color)
        row.addWidget(color_btn)

        bg_btn = QPushButton("背景填充", toolbar)
        bg_btn.clicked.connect(self._fill_background)
        row.addWidget(bg_btn)

        undo_btn = QPushButton("撤销", toolbar)
        undo_btn.clicked.connect(self._undo_last)
        row.addWidget(undo_btn)

        copy_btn = QPushButton("复制到剪贴板", toolbar)
        copy_btn.clicked.connect(self._copy)
        row.addWidget(copy_btn)

        save_btn = QPushButton("另存为...", toolbar)
        save_btn.clicked.connect(self._save_as)
        row.addWidget(save_btn)

        close_btn = QPushButton("关闭", toolbar)
        close_btn.clicked.connect(self.close)
        row.addWidget(close_btn)

        self._status = QLabel("已复制到剪贴板 · 可直接粘贴", toolbar)
        row.addStretch()
        row.addWidget(self._status)

    def _set_tool(self, tool: str) -> None:
        self._tool = tool

    def _on_font_changed(self, font: QFont) -> None:
        font.setPointSize(self._size_box.value())
        self._font = font

    def _on_size_changed(self, size: int) -> None:
        self._font.setPointSize(size)

    def _pick_color(self) -> None:
        color = QColorDialog.getColor(self._color, self, "选择颜色")
        if color.isValid():
            self._color = color

    def _fill_background(self) -> None:
        color = QColorDialog.getColor(QColor("white"), self, "背景填充颜色")
        if not color.isValid():
            return
        self._push_undo()
        self._canvas.fill(color)
        self._preview = self._canvas.copy()
        self.update()
        self._copy()

    def _push_undo(self) -> None:
        self._undo.append(self._canvas.copy())
        if len(self._undo) > self.MAX_UNDO:
            self._undo.pop(0)

    def _undo_last(self) -> None:
        if not self._undo:
            return
        self._canvas = self._undo.pop()
        self._preview = self._canvas.copy()
        self.update()
        self._copy()

    def _copy(self) -> None:
        copy_to_clipboard(self._canvas)
        self._status.setText("已复制到剪贴板 · 可直接粘贴")

    def _save_as(self) -> None:
        default = Path.home() / "Pictures" / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
        path, _ = QFileDialog.getSaveFileName(self, "另存截图", str(default), "PNG 图片 (*.png)")
        if not path:
            return
        try:
            self._canvas.save(path, "PNG")
            self._status.setText(f"已另存为：{path}")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", f"无法保存截图：\n{exc}")

    def _to_image_point(self, pos: QPointF) -> QPointF:
        rect = self._display_rect
        return QPointF(
            (pos.x() - rect.x()) / self._display_scale,
            (pos.y() - rect.y()) / self._display_scale,
        )

    def _draw_shape(self, painter: QPainter, tool: str, start: QPointF, end: QPointF,
                    points: list[QPointF] | None = None) -> None:
        pen = QPen(self._color, max(2, round(4 * self._ratio)))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if tool == "arrow":
            painter.drawLine(start, end)
            angle = math.atan2(end.y() - start.y(), end.x() - start.x())
            head = max(12, 14 * self._ratio)
            p1 = end - QPointF(head * math.cos(angle - 0.5),
                               head * math.sin(angle - 0.5))
            p2 = end - QPointF(head * math.cos(angle + 0.5),
                               head * math.sin(angle + 0.5))
            painter.setBrush(self._color)
            painter.drawPolygon([end, p1, p2])
        elif tool == "ellipse":
            painter.drawEllipse(QRectF(start, end).normalized())
        elif tool == "rect":
            painter.drawRect(QRectF(start, end).normalized())
        elif tool == "pen" and points:
            for a, b in zip(points, points[1:]):
                painter.drawLine(a, b)

    def mousePressEvent(self, event):
        pos = event.position()
        if event.button() != Qt.LeftButton or not self._display_rect.contains(pos.toPoint()):
            return
        point = self._to_image_point(pos)
        if self._tool == "text":
            text, ok = QInputDialog.getText(self, "文字", "输入文字：")
            if ok and text:
                self._push_undo()
                painter = QPainter(self._canvas)
                font = QFont(self._font)
                font.setPointSize(max(8, round(self._font.pointSize() * self._ratio)))
                painter.setFont(font)
                painter.setPen(self._color)
                painter.drawText(point, text)
                painter.end()
                self._preview = self._canvas.copy()
                self.update()
                self._copy()
            return
        self._push_undo()
        self._drawing = True
        self._start = self._end = point
        self._points = [point]

    def mouseMoveEvent(self, event):
        if not self._drawing:
            return
        point = self._to_image_point(event.position())
        self._end = point
        self._points.append(point)
        self._preview = self._canvas.copy()
        painter = QPainter(self._preview)
        self._draw_shape(painter, self._tool, self._start, self._end, self._points)
        painter.end()
        self.update()

    def mouseReleaseEvent(self, event):
        if not self._drawing or event.button() != Qt.LeftButton:
            return
        self._drawing = False
        painter = QPainter(self._canvas)
        self._draw_shape(painter, self._tool, self._start, self._end, self._points)
        painter.end()
        self._preview = self._canvas.copy()
        self.update()
        self._copy()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 140))
        pixmap = QPixmap.fromImage(
            self._preview.scaled(self._display_rect.size(), Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
        )
        painter.drawPixmap(self._display_rect.topLeft(), pixmap)
        painter.setPen(QPen(QColor("black"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(self._display_rect.adjusted(0, 0, -1, -1))


def copy_to_clipboard(image: QImage) -> bool:
    """把 QImage 写入系统剪贴板。"""
    QApplication.clipboard().setImage(image, QClipboard.Clipboard)
    return not QApplication.clipboard().image().isNull()

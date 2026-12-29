"""Windows 截图工具 V1.0.0：热键触发 -> 框选 -> 复制到剪贴板 -> 托盘常驻。"""

import ctypes
from ctypes import wintypes
from datetime import datetime
from io import BytesIO
from pathlib import Path
import sys

import mss
from PIL import Image
from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QClipboard, QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

# DPI 感知由 Qt 自行设置，抓屏时按 devicePixelRatio 将逻辑坐标换算为物理像素

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CTRL = 0x0002
MOD_NOREPEAT = 0x4000
HOTKEY_VK = 0x4A  # J
HOTKEY_LABEL = "Ctrl+Alt+J"
HOTKEY_ID = 1


class WinHotkey:
    """通过 Win32 RegisterHotKey 注册/注销全局热键。"""

    def __init__(self, hwnd: int):
        self._hwnd = hwnd
        self._registered = False
        self._error = 0

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        kernel32.GetLastError.restype = wintypes.DWORD

        self._registered = bool(
            user32.RegisterHotKey(
                wintypes.HWND(hwnd),
                HOTKEY_ID,
                MOD_CTRL | MOD_ALT | MOD_NOREPEAT,
                HOTKEY_VK,
            )
        )
        if not self._registered:
            self._error = kernel32.GetLastError()

    @property
    def error(self) -> int:
        return self._error

    @property
    def ok(self) -> bool:
        return self._registered

    def unregister(self) -> None:
        if self._registered:
            ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(self._hwnd), HOTKEY_ID)
            self._registered = False


class MainWindow(QWidget):
    """常驻主窗口：承载全局热键的原生窗口句柄，并提供退出入口。"""

    hotkey_triggered = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("截图工具 · 运行中")
        self.resize(340, 110)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"按 {HOTKEY_LABEL} 开始框选截图"))
        layout.addWidget(QLabel("框选时按 Esc 取消；可从托盘菜单退出"))

    def nativeEvent(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            self.hotkey_triggered.emit()
            return True, 0
        return False, 0


class SelectionOverlay(QWidget):
    """覆盖全部屏幕的半透明选区遮罩。"""

    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self):
        super().__init__(
            None,
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        self.setGeometry(QApplication.primaryScreen().virtualGeometry())
        self._start = self._end = None
        self._selecting = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start = self._end = event.position().toPoint()
            self._selecting = True
            self.update()

    def mouseMoveEvent(self, event):
        if self._selecting:
            self._end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if self._selecting and event.button() == Qt.LeftButton:
            self._selecting = False
            rect = QRect(self._start, self._end).normalized()
            self.hide()
            if rect.width() >= 2 and rect.height() >= 2:
                self.selected.emit(rect.translated(self.geometry().topLeft()))
            else:
                self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._selecting = False
            self.hide()
            self.cancelled.emit()

    def paintEvent(self, _event):
        painter = QPainter(self)
        if not self._selecting:
            # 激活态要有可见提示，否则全透明遮罩看起来像“无事发生”
            painter.fillRect(self.rect(), QColor(0, 0, 0, 40))
            painter.fillRect(QRect(0, 0, self.width(), 44), QColor(0, 0, 0, 170))
            painter.setPen(QColor("white"))
            painter.drawText(
                QRect(0, 0, self.width(), 44),
                Qt.AlignCenter,
                f"框选截图：按住鼠标左键拖拽选区，Esc 取消（{HOTKEY_LABEL} 可重新唤出）",
            )
            return
        dim = QColor(0, 0, 0, 110)
        rect = QRect(self._start, self._end).normalized()
        bounds = self.rect()
        painter.fillRect(QRect(0, 0, bounds.width(), max(0, rect.top())), dim)
        painter.fillRect(
            QRect(0, rect.bottom(), bounds.width(), max(0, bounds.bottom() - rect.bottom())), dim
        )
        painter.fillRect(QRect(0, rect.top(), max(0, rect.left()), rect.height()), dim)
        painter.fillRect(
            QRect(rect.right(), rect.top(), max(0, bounds.right() - rect.right()), rect.height()), dim
        )
        painter.setPen(QPen(QColor("white"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect)


def capture_region(rect: QRect, virtual_geometry: QRect) -> Image.Image:
    """按 Qt 全局逻辑坐标抓取指定区域，换算为物理像素后返回 Pillow RGB 图像。"""
    screen = QApplication.screenAt(rect.center()) or QApplication.primaryScreen()
    ratio = screen.devicePixelRatio()
    physical = QRect(
        round(rect.x() * ratio),
        round(rect.y() * ratio),
        round(rect.width() * ratio),
        round(rect.height() * ratio),
    )
    with mss.MSS() as sct:
        virtual = sct.monitors[0]
        monitor = {
            "left": virtual["left"] + (physical.x() - round(virtual_geometry.x() * ratio)),
            "top": virtual["top"] + (physical.y() - round(virtual_geometry.y() * ratio)),
            "width": physical.width(),
            "height": physical.height(),
        }
        raw = sct.grab(monitor)
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def copy_to_clipboard(image: Image.Image) -> bool:
    """把截图写入系统剪贴板（主输出），返回是否成功。"""
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    qimage = QImage()
    qimage.loadFromData(buffer.getvalue(), "PNG")
    clipboard = QApplication.clipboard()
    clipboard.setImage(qimage, QClipboard.Clipboard)
    return not clipboard.image().isNull()


def make_tray_icon() -> QIcon:
    """程序内绘制托盘图标，避免额外图片资源依赖。"""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#2b7de9"))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(2, 2, 28, 28, 6, 6)
    painter.setPen(QPen(QColor("white"), 2))
    painter.setBrush(Qt.NoBrush)
    painter.drawRect(8, 7, 16, 16)
    painter.drawLine(13, 26, 19, 26)
    painter.end()
    return QIcon(pixmap)


class PreviewWindow(QWidget):
    """截图预览：主输出为剪贴板，另存为 PNG 由用户自行选择路径。"""

    def __init__(self, image: Image.Image, copied: bool):
        super().__init__()
        self._image = image
        self.setWindowTitle("截图预览")
        self.resize(640, 460)

        buffer = BytesIO()
        image.save(buffer, format="PNG")
        pixmap = QPixmap()
        pixmap.loadFromData(buffer.getvalue(), "PNG")

        picture = QLabel()
        picture.setAlignment(Qt.AlignCenter)
        picture.setPixmap(
            pixmap.scaled(600, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

        status = "已复制到剪贴板" if copied else "复制到剪贴板失败"
        self._status = QLabel(f"尺寸：{image.width} × {image.height} · {status}")
        save_button = QPushButton("另存为...")
        save_button.clicked.connect(self._save_as)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.close)

        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(save_button)
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(picture)
        layout.addWidget(self._status)
        layout.addLayout(buttons)

    def _save_as(self) -> None:
        default = Path.home() / "Pictures" / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, "另存截图", str(default), "PNG 图片 (*.png)"
        )
        if not path:
            return
        try:
            self._image.save(path, format="PNG")
            self._status.setText(f"已另存为：{path}")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", f"无法保存截图：\n{exc}")


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    window = MainWindow()
    hotkey = WinHotkey(int(window.winId()))
    overlay = SelectionOverlay()
    previews: list[PreviewWindow] = []

    def start_selection():
        if overlay.isVisible():
            overlay._selecting = False
            overlay.hide()
        overlay.show()
        overlay.raise_()
        overlay.activateWindow()
        overlay.setFocus()

    def on_selected(rect: QRect):
        image = capture_region(rect, QApplication.primaryScreen().virtualGeometry())
        copied = copy_to_clipboard(image)
        preview = PreviewWindow(image, copied)
        previews.append(preview)
        preview.show()
        preview.raise_()

    window.hotkey_triggered.connect(start_selection)
    overlay.selected.connect(on_selected)
    overlay.cancelled.connect(lambda: None)
    app.aboutToQuit.connect(hotkey.unregister)

    if hotkey.ok:
        print(f"热键 {HOTKEY_LABEL} 注册成功", flush=True)
    else:
        print(f"热键 {HOTKEY_LABEL} 注册失败，错误码 {hotkey.error}", flush=True)
        QMessageBox.warning(
            window,
            "热键注册失败",
            f"{HOTKEY_LABEL} 已被占用（错误码 {hotkey.error}），程序仍运行但无法用热键触发。",
        )

    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("系统托盘不可用，改为显示主窗口", flush=True)
        window.show()
    else:
        tray = QSystemTrayIcon(make_tray_icon(), app)
        tray.setToolTip(f"截图工具 · {HOTKEY_LABEL} 截图")
        menu = QMenu()
        menu.addAction("开始截图", start_selection)
        menu.addAction("显示主窗口", window.show)
        menu.addAction("退出", app.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: start_selection() if reason == QSystemTrayIcon.Trigger else None
        )
        tray.show()
        window.hide()
        print("已隐藏主窗口，托盘图标已就绪", flush=True)

    if "--smoke" in sys.argv:
        QTimer.singleShot(1500, app.quit)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

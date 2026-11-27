# -*- coding: utf-8 -*-
"""
EdgeEnglish 桌面词典
====================

常驻置顶的中英双向翻译小窗。视觉参考 Raycast / Spotlight 一类
「玻璃浮窗 + 键盘优先」的设计语言：

  · 面板：竖向渐变 + 顶部 1px 高光 + 长柔阴影 + 18px 圆角
  · 字体：Segoe UI Variable Display（单词）/ Text（正文）/ Cascadia Mono（音标·键帽）
  · 间距：4 的倍数（4/8/12/16/24）；圆角 6/10/12/18
  · 图标：QPainter 手绘矢量图标，任意 DPI 都清晰
  · 交互：输入框焦点环、候选 ↑↓ 选择 + 回车、键帽提示、最近查询
  · 跟随系统深浅色（Win11）

    python desktop/main.py
    python desktop/main.py --selftest     # 自动查词并截图
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import re
import socket
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VENDOR = os.path.join(ROOT, "server", "vendor")
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)


def _fatal(msg: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, msg, "EdgeEnglish 桌面词典", 0x10)
    except Exception:
        print(msg, file=sys.stderr)
    raise SystemExit(1)


try:
    import PySide6  # noqa: F401
except ImportError:
    _fatal(
        "缺少 Qt 图形库（PySide6），桌面词典无法启动。\n\n"
        "请在项目目录执行：\n\n"
        "python -m pip install --target server\\vendor "
        "-i https://pypi.tuna.tsinghua.edu.cn/simple PySide6-Essentials\n"
    )

from PySide6.QtCore import (  # noqa: E402
    QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, Signal,
)
from PySide6.QtGui import (  # noqa: E402
    QAction, QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
    QLayout, QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy, QStyle,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

API = os.environ.get("EE_API", "http://127.0.0.1:8766")
INSTANCE_PORT = 8767
LOG_PATH = os.environ.get("EE_LOG") or os.path.join(ROOT, "logs", "desktop.log")


def log(msg: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ==========================================================================
# 设计令牌
# ==========================================================================
R_WIN, R_CARD, R_ROW, R_CHIP = 18, 12, 10, 6
F_DISPLAY = ["Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI",
             "Microsoft YaHei UI", "Noto Sans SC"]
F_TEXT = ["Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", "Noto Sans SC"]
F_MONO = ["Cascadia Mono", "Consolas", "Microsoft YaHei UI"]

WIN_W, WIN_H = 460, 470
MIN_W, MIN_H = 380, 320


class Theme:
    def __init__(self, dark: bool = False):
        self.dark = dark
        if dark:
            self.panel_top = QColor(32, 37, 48, 238)
            self.panel_bot = QColor(22, 26, 34, 236)
            self.stroke = QColor(255, 255, 255, 42)
            self.text = "#e9eef7"
            self.muted = "#9aa7ba"
            self.faint = "#76839a"
            self.accent = "#78a9ff"
            self.accent_ink = "#ffffff"
            self.hairline = "rgba(255,255,255,0.10)"
            self.surface = "rgba(255,255,255,0.055)"
            self.hover = "rgba(120,170,255,0.16)"
            self.accent_soft = "rgba(120,169,255,0.16)"
            self.input_bg = "rgba(255,255,255,0.07)"
            self.input_border = "rgba(255,255,255,0.12)"
            self.shadow = QColor(0, 0, 0, 140)
            self.danger = "#ff9b8f"
            self.accent_hover = "#5f96ff"
            self.accent_press = "#4d85f0"
            self.scroll = "rgba(255,255,255,0.22)"
        else:
            self.panel_top = QColor(255, 255, 255, 236)
            self.panel_bot = QColor(245, 249, 254, 234)
            self.stroke = QColor(255, 255, 255, 225)
            self.text = "#0f172a"
            self.muted = "#5b6779"
            self.faint = "#94a3b8"
            self.accent = "#2563eb"
            self.accent_ink = "#ffffff"
            self.hairline = "rgba(15,23,42,0.075)"
            self.surface = "rgba(15,23,42,0.035)"
            self.hover = "rgba(37,99,235,0.08)"
            self.accent_soft = "rgba(37,99,235,0.10)"
            self.input_bg = "rgba(255,255,255,0.80)"
            self.input_border = "rgba(15,23,42,0.10)"
            self.shadow = QColor(15, 23, 42, 74)
            self.danger = "#d92d20"
            self.accent_hover = "#1d4ed8"
            self.accent_press = "#1e40af"
            self.scroll = "rgba(15,23,42,0.18)"


# ==========================================================================
# 后端
# ==========================================================================
class ApiError(RuntimeError):
    pass


def api(path: str, payload=None, timeout: int = 180, method: str | None = None):
    url = API + path
    if payload is None and method is None:
        req = urllib.request.Request(url, method="GET")
    else:
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method=method or "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as e:
        raise ApiError("本地服务没启动。请先双击「后台静默启动.vbs」再试。") from e
    except Exception as e:
        raise ApiError(str(e)) from e


class Task(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


def keep(task: Task, store: list) -> Task:
    store.append(task)

    def _cleanup():
        try:
            store.remove(task)
        except ValueError:
            pass

    task.finished.connect(_cleanup)
    task.start()
    return task


# ==========================================================================
# 手绘矢量图标
# ==========================================================================
def draw_glyph(p: QPainter, name: str, s: float, color: str, pen_w: float = 1.45) -> None:
    """在 (0,0)-(s,s) 的局部坐标里画一个线性图标。

    不用 QIcon / QPixmap：QIcon 在非整数缩放（1.25/1.5 倍屏）下会算错
    尺寸，导致图标画不出来。直接画到按钮的 paintEvent 里最稳。
    """
    pen = QPen(QColor(color), pen_w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "search":
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.52, s * 0.52))
        p.drawLine(QPointF(s * 0.63, s * 0.63), QPointF(s * 0.86, s * 0.86))
    elif name == "star":
        path = QPainterPath()
        cx, cy, r = s / 2, s / 2, s * 0.40
        for i in range(5):
            a1 = math.radians(-90 + i * 72)
            a2 = math.radians(-90 + i * 72 + 36)
            p1 = QPointF(cx + r * math.cos(a1), cy + r * math.sin(a1))
            p2 = QPointF(cx + r * 0.44 * math.cos(a2), cy + r * 0.44 * math.sin(a2))
            if i == 0:
                path.moveTo(p1)
            else:
                path.lineTo(p1)
            path.lineTo(p2)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "speaker":
        path = QPainterPath()
        path.moveTo(QPointF(s * 0.16, s * 0.38))
        path.lineTo(QPointF(s * 0.30, s * 0.38))
        path.lineTo(QPointF(s * 0.48, s * 0.22))
        path.lineTo(QPointF(s * 0.48, s * 0.78))
        path.lineTo(QPointF(s * 0.30, s * 0.62))
        path.lineTo(QPointF(s * 0.16, s * 0.62))
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(s * 0.46, s * 0.28, s * 0.32, s * 0.44), -62 * 16, 124 * 16)
    elif name == "sparkle":
        path = QPainterPath()
        cx, cy = s * 0.44, s * 0.56
        r1, r2 = s * 0.34, s * 0.09
        path.moveTo(QPointF(cx, cy - r1))
        path.quadTo(QPointF(cx + r2, cy - r2), QPointF(cx + r1, cy))
        path.quadTo(QPointF(cx + r2, cy + r2), QPointF(cx, cy + r1))
        path.quadTo(QPointF(cx - r2, cy + r2), QPointF(cx - r1, cy))
        path.quadTo(QPointF(cx - r2, cy - r2), QPointF(cx, cy - r1))
        p.drawPath(path)
        small = QPainterPath()
        scx, scy, sr = s * 0.80, s * 0.22, s * 0.12
        small.moveTo(QPointF(scx, scy - sr))
        small.quadTo(QPointF(scx + sr * 0.3, scy - sr * 0.3), QPointF(scx + sr, scy))
        small.quadTo(QPointF(scx + sr * 0.3, scy + sr * 0.3), QPointF(scx, scy + sr))
        small.quadTo(QPointF(scx - sr * 0.3, scy + sr * 0.3), QPointF(scx - sr, scy))
        small.quadTo(QPointF(scx - sr * 0.3, scy - sr * 0.3), QPointF(scx, scy - sr))
        p.drawPath(small)
    elif name == "pin":
        p.drawLine(QPointF(s * 0.5, s * 0.14), QPointF(s * 0.5, s * 0.38))
        path = QPainterPath()
        path.moveTo(QPointF(s * 0.26, s * 0.38))
        path.lineTo(QPointF(s * 0.74, s * 0.38))
        path.lineTo(QPointF(s * 0.63, s * 0.60))
        path.lineTo(QPointF(s * 0.37, s * 0.60))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.5, s * 0.60), QPointF(s * 0.5, s * 0.86))
    elif name == "close":
        p.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
        p.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))
    elif name == "minus":
        p.drawLine(QPointF(s * 0.26, s * 0.5), QPointF(s * 0.74, s * 0.5))
    elif name == "copy":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.30, s * 0.44, s * 0.48), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.18, s * 0.46, s * 0.34), 2.0, 2.0)


def make_icon(name: str, color: str, size: int = 18) -> QIcon:
    """给托盘/窗口图标用。按钮里请直接用 draw_glyph（避免 DPI 缩放问题）。"""
    pm = QPixmap(size * 4, size * 4)
    pm.setDevicePixelRatio(4.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(4.0, 4.0)
    draw_glyph(p, name, float(size), color, 1.45)
    p.end()
    return QIcon(pm)


# ==========================================================================
# 构件
# ==========================================================================
class RoundFrame(QFrame):
    def __init__(self, theme: Theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.setObjectName("panel")

    def paintEvent(self, ev):  # noqa: N802
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, R_WIN, R_WIN)

        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, t.panel_top)
        grad.setColorAt(1.0, t.panel_bot)
        p.fillPath(path, grad)

        p.save()
        p.setClipPath(path)
        hl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + 30))
        hl.setColorAt(0.0, QColor(255, 255, 255, 22 if t.dark else 130))
        hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 30), hl)
        p.restore()

        p.setPen(QPen(t.stroke, 1))
        p.drawPath(path)


def add_shadow(widget, theme: Theme):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(54)
    eff.setColor(theme.shadow)
    eff.setOffset(0, 14)
    widget.setGraphicsEffect(eff)
    return eff


def hline(theme: Theme) -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background:{theme.hairline};border:none;")
    return line


def font_of(families, pt, weight=QFont.Normal, italic=False, tracking=None) -> QFont:
    f = QFont()
    f.setFamilies(list(families))
    f.setPointSizeF(pt)
    f.setWeight(weight)
    f.setItalic(italic)
    if tracking is not None:
        f.setLetterSpacing(QFont.AbsoluteSpacing, tracking)
    return f


class Glyph(QWidget):
    """一个只会画矢量字形的小控件（替代 QLabel+QPixmap 图标）。"""

    def __init__(self, name: str, theme: Theme, px: int = 14, color: str | None = None,
                 parent=None):
        super().__init__(parent)
        self._name = name
        self._ink = color
        self.theme = theme
        self._px = px
        self.setFixedSize(px, px)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def set_ink(self, color: str):
        self._ink = color
        self.update()

    def apply_theme(self, theme: Theme):
        self.theme = theme
        self.update()

    def paintEvent(self, ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        ink = self._ink or self.theme.muted
        draw_glyph(p, self._name, float(self._px), ink, 1.35)


class IconButton(QAbstractButton):
    """自己画字形的图标按钮。

    不用 setIcon(QIcon)：QIcon 在 1.25/1.5 倍这类非整数缩放下会算错
    像素尺寸，导致图标整个画不出来（表现为"按钮上什么都没有"）。
    """

    def __init__(self, icon_name, theme: Theme, tip="", size=20, glyph=11, parent=None):
        super().__init__(parent)
        self.theme = theme
        self._name = icon_name
        self._glyph = glyph
        self._ink = None
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.setFocusPolicy(Qt.NoFocus)
        self.apply_theme(theme)

    def apply_theme(self, theme: Theme):
        self.theme = theme
        self.update()

    def set_glyph(self, name: str):
        self._name = name
        self.update()

    def set_ink(self, color: str | None):
        self._ink = color
        self.update()

    def enterEvent(self, ev):  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, ev):  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, ev):  # noqa: N802
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = None
        if not self.isEnabled():
            bg = None
        elif self.isDown():
            bg = QColor(t.accent)
            bg.setAlpha(46)
        elif self._hover:
            bg = QColor(t.text)
            bg.setAlpha(20)
        if bg is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(r, 6, 6)
        ink = self._ink
        if ink is None:
            ink = t.muted if self.isEnabled() else t.faint
        g = float(self._glyph)
        p.translate((self.width() - g) / 2.0, (self.height() - g) / 2.0)
        draw_glyph(p, self._name, g, ink, 1.35)


class KeyChip(QLabel):
    def __init__(self, text, theme: Theme, parent=None):
        super().__init__(text, parent)
        self.setFont(font_of(F_MONO, 7.4))
        self.apply_theme(theme)

    def apply_theme(self, theme: Theme):
        self.setStyleSheet(f"""
            QLabel {{
                color:{theme.faint}; background:{theme.surface};
                border:1px solid {theme.hairline}; border-radius:5px;
                padding:1px 5px;
            }}
        """)


class ElideLabel(QLabel):
    """单行文字 + 超宽自动打省略号。

    普通 QLabel 遇到长文本会把 minimumSizeHint 撑大，进而把外层
    QScrollArea 顶出横向滚动条；但把 sizePolicy 设成 Ignored 又会让
    Qt 认为它不需要宽度，直接被压成 0 宽（英文单词就"看不见"了）。

    正确做法：sizeHint 按完整文本算（所以能正常显示、也能被压缩），
    minimumSizeHint 给 0 宽度（所以再窄也不会顶爆布局）。
    """

    def __init__(self, text="", theme=None, mode=Qt.ElideRight, max_w: int = 0, parent=None):
        super().__init__(parent)
        self._full = text or ""
        self._mode = mode
        self._max_w = max_w
        self._ink = (theme or Theme()).text
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setText(text)

    def set_ink(self, color: str):
        self._ink = color
        self.update()

    def setText(self, text):  # noqa: N802
        self._full = text or ""
        super().setText(self._full)
        self.setToolTip(self._full)
        self.updateGeometry()
        self.update()

    def full_text(self) -> str:
        return self._full

    def _metrics(self) -> QFontMetrics:
        return QFontMetrics(self.font())

    def sizeHint(self):  # noqa: N802
        fm = self._metrics()
        w = fm.horizontalAdvance(self._full) + 4
        if self._max_w:
            w = min(w, self._max_w)
        h = max(fm.height() + 2, super().sizeHint().height())
        return QSize(w, h)

    def minimumSizeHint(self):  # noqa: N802
        # 宽度可以为 0：允许被压缩，压缩时靠省略号显示
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setFont(self.font())
        p.setPen(QColor(self._ink))
        fm = p.fontMetrics()
        txt = fm.elidedText(self._full, self._mode, max(0, self.width() - 2))
        p.drawText(self.rect(), int(self.alignment()), txt)


class FlowLayout(QLayout):
    """自动换行的流式布局：chip 放不下就换行，绝不横向溢出。"""

    def __init__(self, parent=None, spacing=5):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, width):  # noqa: N802
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = area.x(), area.y(), 0
        sp = self._spacing
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > area.right() + 1 and line_h > 0:
                x = area.x()
                y += line_h + sp
                line_h = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + sp
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class CandidateRow(QWidget):
    clicked = Signal(str)

    def __init__(self, word: str, meta: str, theme: Theme, parent=None):
        super().__init__(parent)
        self.word = word
        self.theme = theme
        self._hover = False
        self._active = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(8)

        self.lab_word = ElideLabel(word, theme, mode=Qt.ElideRight, max_w=170)
        self.lab_word.setFont(font_of(F_TEXT, 10.2, QFont.DemiBold))
        self.lab_meta = ElideLabel(meta, theme, mode=Qt.ElideRight)
        self.lab_meta.setFont(font_of(F_TEXT, 9.0))
        self.lab_meta.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        lay.addWidget(self.lab_word, 0, Qt.AlignVCenter)
        lay.addWidget(self.lab_meta, 1, Qt.AlignVCenter)
        self.apply_theme(theme)

    def apply_theme(self, theme: Theme):
        self.theme = theme
        self.lab_word.set_ink(theme.text)
        self.lab_meta.set_ink(theme.muted)
        self.lab_word.setStyleSheet("background:transparent;")
        self.lab_meta.setStyleSheet("background:transparent;")
        self._paint()

    def _paint(self):
        t = self.theme
        if self._active:
            bg, border = t.accent_soft, t.accent
        elif self._hover:
            bg, border = t.hover, "transparent"
        else:
            bg, border = "transparent", "transparent"
        self.setStyleSheet(f"""
            QWidget {{ background:{bg}; border:1px solid {border};
                       border-radius:{R_ROW}px; }}
        """)

    def set_active(self, on: bool):
        self._active = on
        self._paint()

    def enterEvent(self, ev):  # noqa: N802
        self._hover = True
        self._paint()

    def leaveEvent(self, ev):  # noqa: N802
        self._hover = False
        self._paint()

    def mouseReleaseEvent(self, ev):  # noqa: N802
        if ev.button() == Qt.LeftButton:
            self.clicked.emit(self.word)


class Section(QFrame):
    def __init__(self, title: str, body: QWidget, theme: Theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 8, 11, 9)
        lay.setSpacing(4)
        self.lab_title = QLabel(title.upper())
        self.lab_title.setFont(font_of(F_TEXT, 7.4, QFont.DemiBold, tracking=0.7))
        lay.addWidget(self.lab_title)
        lay.addWidget(body)
        self.setStyleSheet(f"""
            QFrame {{ background:{theme.surface}; border:none;
                      border-radius:{R_CARD}px; }}
        """)
        self.lab_title.setStyleSheet(f"color:{theme.faint};background:transparent;")


# ==========================================================================
# 主窗口
# ==========================================================================
class DesktopDict(QWidget):
    show_requested = Signal()

    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    HWND_TOPMOST = -1
    HWND_NOTOPMOST = -2
    user32 = ctypes.windll.user32

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("EdgeEnglish 桌面词典")
        self.setMinimumSize(MIN_W, MIN_H)

        icon_path = os.path.join(ROOT, "extension", "icons", "icon48.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.theme = Theme(dark=self._system_dark())
        self._threads: list[Task] = []
        self._req_id = 0
        self._current: dict = {}
        self._drag_from: QPoint | None = None
        self._resize_from: QPoint | None = None
        self._resize_size: QSize | None = None
        self._cand_rows: list[CandidateRow] = []
        self._cand_index = -1
        self._recent: list[str] = []
        self._pinned = True
        self._speak_word = ""
        self._loading_bars: list[QFrame] = []
        self._dots: list[QLabel] = []
        self._loading_tick = 0
        self._loading_timer = QTimer(self)
        self._loading_timer.timeout.connect(self._tick_loading)

        self._build_ui()
        self._restore_geometry()
        self.show_requested.connect(self.show_and_focus)
        log(f"窗口创建完成 ({self.x()},{self.y()}) {self.width()}x{self.height()} "
            f"深色={self.theme.dark}")

        app = QApplication.instance()
        if app is not None:
            try:
                app.styleHints().colorSchemeChanged.connect(self._on_scheme_changed)
            except Exception:
                pass

    # ---------------- 系统配色 ----------------
    @staticmethod
    def _system_dark() -> bool:
        try:
            return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            return False

    def _on_scheme_changed(self, *_):
        dark = self._system_dark()
        if dark == self.theme.dark:
            return
        log(f"系统配色切换 → {'深色' if dark else '浅色'}")
        self.theme = Theme(dark=dark)
        add_shadow(self.frame, self.theme)
        self.frame.theme = self.theme
        self.frame.update()
        self.apply_theme()
        self.show_empty() if not self._current else None

    # ---------------- 界面 ----------------
    def _build_ui(self):
        t = self.theme
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 22)

        self.frame = RoundFrame(t, self)
        add_shadow(self.frame, t)
        outer.addWidget(self.frame)

        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(15, 13, 15, 13)
        lay.setSpacing(0)

        # 标题栏
        head = QHBoxLayout()
        head.setSpacing(4)
        self.dot = QLabel("●")
        self.dot.setFont(font_of(F_TEXT, 6.5))
        self.lab_title = QLabel("桌面词典")
        self.lab_title.setFont(font_of(F_TEXT, 9.6, QFont.DemiBold))
        self.head_hint = KeyChip("Ctrl+Alt+E", t)
        self.btn_pin = IconButton("pin", t, "取消置顶 / 恢复置顶", 20, 11)
        self.btn_pin.clicked.connect(self.toggle_pin)
        self.btn_hide = IconButton("minus", t, "收进托盘", 20, 11)
        self.btn_hide.clicked.connect(lambda: self.hide_to_tray("点最小化"))
        self.btn_close = IconButton("close", t, "收进托盘（不退出）", 20, 11)
        self.btn_close.clicked.connect(lambda: self.hide_to_tray("点关闭"))
        head.addWidget(self.dot)
        head.addWidget(self.lab_title)
        head.addStretch(1)
        head.addWidget(self.head_hint)
        head.addSpacing(6)
        head.addWidget(self.btn_pin)
        head.addWidget(self.btn_hide)
        head.addWidget(self.btn_close)
        head.setContentsMargins(0, 1, 0, 1)
        lay.addLayout(head)
        lay.addSpacing(10)

        # 搜索框
        self.search_box = QFrame()
        self.search_box.setObjectName("searchbox")
        bx = QHBoxLayout(self.search_box)
        bx.setContentsMargins(9, 6, 7, 6)
        bx.setSpacing(7)
        self.glyph_search = Glyph("search", t, 14)
        self.input = QLineEdit()
        self.input.setFrame(False)
        self.input.setPlaceholderText("输入中文或英文，回车翻译…")
        self.input.setFont(font_of(F_TEXT, 11.0))
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self.on_search)
        self.input.textChanged.connect(self._on_text_changed)
        self.input.installEventFilter(self)
        self.btn_go = IconButton("search", t, "翻译（Enter）", 22, 12)
        self.btn_go.clicked.connect(self.on_search)
        bx.addWidget(self.glyph_search)
        bx.addWidget(self.input, 1)
        bx.addWidget(self.btn_go)
        lay.addWidget(self.search_box)
        lay.addSpacing(8)

        # 状态行
        meta = QHBoxLayout()
        meta.setSpacing(4)
        self.dir_label = QLabel("自动识别方向")
        self.dir_label.setFont(font_of(F_TEXT, 8.6))
        self.status = QLabel("就绪")
        self.status.setFont(font_of(F_TEXT, 8.6))
        self.btn_copy = IconButton("copy", t, "复制结果", 20, 11)
        self.btn_copy.clicked.connect(self.on_copy)
        self.btn_ai = IconButton("sparkle", t, "AI 详解 / 更地道的翻译", 20, 12)
        self.btn_ai.clicked.connect(self.on_ai)
        self.btn_speak = IconButton("speaker", t, "朗读", 20, 12)
        self.btn_speak.clicked.connect(self.on_speak)
        meta.addWidget(self.dir_label)
        meta.addStretch(1)
        meta.addWidget(self.status)
        meta.addSpacing(2)
        meta.addWidget(self.btn_copy)
        meta.addWidget(self.btn_ai)
        meta.addWidget(self.btn_speak)
        lay.addLayout(meta)
        lay.addSpacing(4)
        lay.addWidget(hline(t))

        # 结果区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.body = QWidget()
        self.body.setMinimumWidth(0)
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 6, 2, 4)
        self.body_lay.setSpacing(6)
        self.body_lay.addStretch(1)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

        # 底部
        lay.addWidget(hline(t))
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 8, 0, 0)
        foot.setSpacing(6)
        self.btn_save = QPushButton("★ 保存单词")
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.setFont(font_of(F_TEXT, 9.2, QFont.DemiBold))
        self.btn_save.clicked.connect(self.on_save)
        self.kb_enter = KeyChip("Enter", t)
        self.kb_esc = KeyChip("Esc", t)
        self.lab_enter = QLabel("翻译")
        self.lab_esc = QLabel("收起")
        foot.addWidget(self.btn_save)
        foot.addStretch(1)
        foot.addWidget(self.kb_enter)
        foot.addWidget(self.lab_enter)
        foot.addSpacing(4)
        foot.addWidget(self.kb_esc)
        foot.addWidget(self.lab_esc)
        lay.addLayout(foot)

        self.apply_theme()
        self.show_empty()

    # ---------------- 主题应用 ----------------
    def apply_theme(self):
        t = self.theme
        self.dot.setStyleSheet(f"color:{t.accent};background:transparent;")
        self.lab_title.setStyleSheet(f"color:{t.text};background:transparent;")
        self.dir_label.setStyleSheet(
            f"QLabel {{ color:{t.muted}; background:{t.surface};"
            f" border:1px solid {t.hairline}; border-radius:6px; padding:1px 7px; }}")
        self.status.setStyleSheet(f"color:{t.faint};background:transparent;")
        for b in (self.btn_pin, self.btn_hide, self.btn_close, self.btn_go,
                  self.btn_ai, self.btn_speak, self.btn_copy):
            b.apply_theme(t)
        self.head_hint.apply_theme(t)
        self.kb_enter.apply_theme(t)
        self.kb_esc.apply_theme(t)
        for lab in (self.lab_enter, self.lab_esc):
            lab.setStyleSheet(f"color:{t.faint};background:transparent;font-size:11px;")

        self.search_box.setStyleSheet(f"""
            QFrame#searchbox {{
                background:{t.input_bg};
                border:1px solid {t.input_border};
                border-radius:{R_CARD}px;
            }}
            QLineEdit {{ background:transparent; border:none; color:{t.text}; }}
            QLineEdit:focus {{ border:none; }}
        """)
        self.glyph_search.set_ink(t.muted)

        self.btn_save.setStyleSheet(f"""
            QPushButton {{
                background:{t.accent}; color:{t.accent_ink}; border:none;
                border-radius:9px; padding:7px 14px;
            }}
            QPushButton:hover {{ background:{t.accent_hover}; }}
            QPushButton:pressed {{ background:{t.accent_press}; }}
            QPushButton:disabled {{ background:{t.surface}; color:{t.faint}; }}
        """)

        self.scroll.setStyleSheet(f"""
            QScrollArea {{ background:transparent; border:none; }}
            QScrollArea > QWidget > QWidget {{ background:transparent; }}
            QScrollBar:vertical {{ width:8px; background:transparent; margin:2px 0; }}
            QScrollBar::handle:vertical {{ background:{t.scroll}; border-radius:4px; min-height:26px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
        """)
        self.body.setStyleSheet("background:transparent;")
        self.btn_pin.set_ink(t.accent if self._pinned else None)
        self.frame.update()

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.input and ev.type() == ev.Type.KeyPress and self._cand_rows:
            if ev.key() == Qt.Key_Down:
                self._move_candidate(1)
                return True
            if ev.key() == Qt.Key_Up:
                self._move_candidate(-1)
                return True
        return super().eventFilter(obj, ev)

    # ---------------- 拖动 / 拉伸 ----------------
    def mousePressEvent(self, ev):  # noqa: N802
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position().toPoint()
        if self._in_resize_zone(pos):
            self._resize_from = pos
            self._resize_size = self.size()
        else:
            self._drag_from = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
        ev.accept()

    def mouseMoveEvent(self, ev):  # noqa: N802
        if self._resize_from is not None and self._resize_size is not None:
            d = ev.position().toPoint() - self._resize_from
            self.resize(max(MIN_W, self._resize_size.width() + d.x()),
                        max(MIN_H, self._resize_size.height() + d.y()))
            ev.accept()
            return
        if self._drag_from is not None and ev.buttons() & Qt.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag_from)
            ev.accept()

    def mouseReleaseEvent(self, ev):  # noqa: N802
        self._drag_from = None
        self._resize_from = None
        self._resize_size = None
        self._save_geometry()
        ev.accept()

    def _in_resize_zone(self, pos: QPoint) -> bool:
        return pos.x() > self.width() - 24 and pos.y() > self.height() - 24

    # ---------------- 位置记忆 ----------------
    def _settings_file(self) -> str:
        # 允许用环境变量重定向（测试用，避免动到用户真实的窗口位置/置顶状态）
        override = os.environ.get("EE_SETTINGS")
        if override:
            os.makedirs(os.path.dirname(override) or ".", exist_ok=True)
            return override
        d = os.path.join(os.environ.get("APPDATA") or ROOT, "EdgeEnglish")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "desktop.json")

    def _restore_geometry(self):
        cfg = {}
        try:
            with open(self._settings_file(), "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            pass
        self._recent = [r for r in (cfg.get("recent") or []) if isinstance(r, str)][:6]
        self._pinned = bool(cfg.get("pinned", True))
        screen = QApplication.primaryScreen().availableGeometry()
        w = max(MIN_W, min(int(cfg.get("w") or WIN_W), screen.width() - 40))
        h = max(MIN_H, min(int(cfg.get("h") or WIN_H), screen.height() - 40))
        x = cfg.get("x")
        y = cfg.get("y")
        if x is None or y is None:
            x = screen.right() - w - 40
            y = screen.top() + 110
        x = max(screen.left(), min(int(x), screen.right() - w))
        y = max(screen.top(), min(int(y), screen.bottom() - 120))
        self.setGeometry(QRect(int(x), int(y), w, h))
        self._apply_pin(self._pinned, refresh=False)

    def _save_geometry(self):
        try:
            with open(self._settings_file(), "w", encoding="utf-8") as f:
                json.dump({"x": self.x(), "y": self.y(), "w": self.width(), "h": self.height(),
                           "pinned": self._pinned, "recent": self._recent[:6]},
                          f, ensure_ascii=False)
        except Exception:
            pass

    def _apply_pin(self, on: bool, refresh: bool = True):
        self._pinned = on
        flags = self.windowFlags()
        self.setWindowFlags(flags | Qt.WindowStaysOnTopHint if on
                            else flags & ~Qt.WindowStaysOnTopHint)
        if refresh and self.isVisible():
            self.show()

    def toggle_pin(self):
        self._apply_pin(not self._pinned)
        self.apply_theme()
        self.status.setText("已取消置顶" if not self._pinned else "已恢复置顶")
        self._save_geometry()
        log(f"置顶 = {self._pinned}")

    # ---------------- 显示 / 隐藏 ----------------
    def show_and_focus(self):
        try:
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized | Qt.WindowActive)
            self.showNormal()
            self.show()
            self.raise_()
            self.activateWindow()
            self.user32.SetWindowPos(
                int(self.winId()),
                self.HWND_TOPMOST if self._pinned else self.HWND_NOTOPMOST,
                0, 0, 0, 0, self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_SHOWWINDOW)
        except Exception as e:
            log(f"show_and_focus 出错: {e}")
        self.input.setFocus()
        self.input.selectAll()
        log(f"显示窗口 ({self.x()},{self.y()}) 可见={self.isVisible()} 置顶={self._pinned}")

    def hide_to_tray(self, reason: str = "手动"):
        self._save_geometry()
        self.hide()
        log(f"隐藏到托盘（{reason}）")
        tray = getattr(self, "_tray", None)
        if tray and not getattr(self, "_tray_tip_shown", False):
            self._tray_tip_shown = True
            try:
                tray.showMessage("桌面词典还在运行",
                                 "窗口已收进托盘；按 Ctrl+Alt+E 或点托盘图标可重新打开。",
                                 QSystemTrayIcon.Information, 3500)
            except Exception:
                pass

    def keyPressEvent(self, ev):  # noqa: N802
        if ev.key() == Qt.Key_Escape:
            self.hide_to_tray("按了 Esc")
            return
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and self._cand_index >= 0:
            self.lookup_english(self._cand_rows[self._cand_index].word)
            return
        super().keyPressEvent(ev)

    # ---------------- 基础构件 ----------------
    def _clear_body(self):
        self._stop_loading()
        self._cand_rows = []
        self._cand_index = -1
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _lab(self, text: str, html=False) -> QLabel:
        lab = QLabel(text)
        if html:
            lab.setTextFormat(Qt.RichText)
            lab.setWordWrap(True)
        lab.setStyleSheet(f"color:{self.theme.text};background:transparent;")
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return lab

    def _h(self, text: str, pt: float, weight=QFont.Normal, families=None,
           color=None, tracking=None, wrap=False) -> QLabel:
        lab = QLabel(text)
        lab.setFont(font_of(families or F_TEXT, pt, weight, tracking=tracking))
        lab.setStyleSheet(f"color:{color or self.theme.text};background:transparent;")
        lab.setWordWrap(wrap)
        return lab

    def _enable_actions(self, any_result: bool, save=False, speak=False, ai=False, copy=False):
        self.btn_save.setEnabled(save)
        self.btn_speak.setEnabled(speak)
        self.btn_ai.setEnabled(ai)
        self.btn_copy.setEnabled(copy)

    # ---------------- 空态 ----------------
    def show_empty(self):
        self._clear_body()
        self._enable_actions(False)
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 18, 0, 8)
        v.setSpacing(6)
        hero = self._h("查一个词试试", 12.0, QFont.DemiBold,
                       families=F_DISPLAY, color=self.theme.muted, tracking=-0.2)
        hero.setAlignment(Qt.AlignHCenter)
        v.addWidget(hero)
        tips = self._h("中文 → 英文　·　英文 → 中文　·　整句翻译", 9.0, color=self.theme.faint)
        tips.setAlignment(Qt.AlignHCenter)
        v.addWidget(tips)
        if self._recent:
            v.addSpacing(10)
            title = self._h("最近查询", 7.6, QFont.DemiBold, color=self.theme.faint, tracking=0.7)
            title.setAlignment(Qt.AlignHCenter)
            v.addWidget(title)
            v.addSpacing(2)
            rows = QVBoxLayout()
            rows.setSpacing(4)
            for text in self._recent[:4]:
                chip = QPushButton(text)
                chip.setCursor(Qt.PointingHandCursor)
                chip.setFont(font_of(F_TEXT, 9.2))
                chip.setStyleSheet(f"""
                    QPushButton {{
                        text-align:left; background:{self.theme.surface};
                        color:{self.theme.muted}; border:1px solid {self.theme.hairline};
                        border-radius:{R_ROW}px; padding:6px 10px;
                    }}
                    QPushButton:hover {{ background:{self.theme.hover}; color:{self.theme.text}; }}
                """)
                chip.clicked.connect(lambda _=False, s=text: self._recent_lookup(s))
                rows.addWidget(chip)
            v.addLayout(rows)
        self.body_lay.addWidget(wrap)
        self.body_lay.addStretch(1)

    def _recent_lookup(self, text: str):
        self.input.setText(text)
        self.on_search()

    # ---------------- 载入动画 ----------------
    def render_loading(self, text="查询中"):
        self._clear_body()
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(2, 12, 2, 6)
        v.setSpacing(9)
        head = QHBoxLayout()
        head.setSpacing(5)
        head.addWidget(self._h(text, 9.2, color=self.theme.muted))
        self._dots = []
        for _ in range(3):
            d = QLabel("●")
            d.setFont(font_of(F_TEXT, 6.5))
            self._dots.append(d)
            head.addWidget(d)
        head.addStretch(1)
        v.addLayout(head)
        self._loading_bars = []
        for frac in (0.55, 0.92, 0.72):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            bar = QFrame()
            bar.setFixedHeight(11)
            rl.addWidget(bar)
            rest = QWidget()
            rest.setFixedWidth(int((1 - frac) * 320))
            rl.addWidget(rest)
            v.addWidget(row)
            self._loading_bars.append(bar)
        self.body_lay.addWidget(wrap)
        self.body_lay.addStretch(1)
        self._loading_tick = 0
        self._tick_loading()
        self._loading_timer.start(240)

    def _stop_loading(self):
        self._loading_timer.stop()
        self._loading_bars = []
        self._dots = []

    def _tick_loading(self):
        self._loading_tick = (self._loading_tick + 1) % 6
        t = self.theme
        col = QColor(t.accent)
        for i, d in enumerate(self._dots):
            a = 1.0 if (self._loading_tick // 2) % 3 == i else 0.22
            d.setStyleSheet(f"color:rgba({col.red()},{col.green()},{col.blue()},{a});"
                            f"background:transparent;")
        for i, bar in enumerate(self._loading_bars):
            a = 0.04 + 0.07 * (((self._loading_tick + i * 2) % 6) / 5.0)
            bar.setStyleSheet(f"background:rgba({col.red()},{col.green()},{col.blue()},{a:.3f});"
                              f"border-radius:5px;")

    def render_error(self, msg: str):
        self._clear_body()
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(2, 14, 2, 8)
        v.setSpacing(6)
        v.addWidget(self._h("出错了", 10.0, QFont.DemiBold, color=self.theme.danger))
        body = self._h(msg, 9.2, color=self.theme.muted, wrap=True)
        v.addWidget(body)
        self.body_lay.addWidget(wrap)
        self.body_lay.addStretch(1)

    # ---------------- 英 → 中 ----------------
    def _meaning_row(self, line: str) -> QWidget:
        m = re.match(r"^([a-z]{1,6}\.\s*(?:&\s*[a-z]{1,6}\.\s*)?)(.+)$", line, re.I)
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(2, 0, 2, 0)
        h.setSpacing(8)
        if m:
            pos = QLabel(m.group(1).strip())
            pos.setFont(font_of(F_TEXT, 8.8, QFont.DemiBold, italic=True))
            pos.setFixedWidth(42)
            pos.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            pos.setStyleSheet(f"color:{self.theme.accent};background:transparent;")
            h.addWidget(pos)
            txt = m.group(2).strip()
        else:
            pad = QWidget()
            pad.setFixedWidth(42)
            h.addWidget(pad)
            txt = line
        body = self._h(txt, 10.2, wrap=True)
        h.addWidget(body, 1)
        return holder

    def _word_head(self, word: str, phonetic: str = "", badge: str = "") -> QWidget:
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(2, 2, 0, 0)
        hl.setSpacing(9)
        hl.setAlignment(Qt.AlignBottom)
        wlabel = ElideLabel(word, self.theme)
        wlabel.setFont(font_of(F_DISPLAY, 19.0, QFont.DemiBold, tracking=-0.45))
        wlabel.set_ink(self.theme.text)
        wlabel.setStyleSheet("background:transparent;")
        hl.addWidget(wlabel, 1)
        if phonetic:
            ph = QLabel(f"/{str(phonetic).strip('/')}/")
            ph.setFont(font_of(F_MONO, 8.6))
            ph.setStyleSheet(f"color:{self.theme.faint};background:transparent;")
            ph.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            hl.addWidget(ph)
        if badge:
            b = QLabel(badge)
            b.setFont(font_of(F_TEXT, 8.0, QFont.DemiBold))
            b.setStyleSheet(f"""
                QLabel {{ background:{self.theme.accent_soft}; color:{self.theme.accent};
                         border-radius:6px; padding:2px 7px; }}
            """)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            hl.addWidget(b)
        return head

    def _chips(self, items, size_pt: float = 8.4) -> QWidget:
        """一排 chip，放不下自动换行（绝不横向溢出）。"""
        holder = QWidget()
        pol = holder.sizePolicy()
        pol.setHeightForWidth(True)
        holder.setSizePolicy(pol)
        lay = FlowLayout(holder, spacing=5)
        for text in items:
            chip = QLabel(text)
            chip.setFont(font_of(F_TEXT, size_pt))
            chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            chip.setStyleSheet(f"""
                QLabel {{ background:{self.theme.accent_soft}; color:{self.theme.accent};
                         border-radius:{R_CHIP}px; padding:2px 7px; }}
            """)
            lay.addWidget(chip)
        return holder

    def render_word_en_zh(self, res: dict):
        e = res.get("entry") or {}
        self._clear_body()
        word = e.get("word") or res.get("query", "")
        self._speak_word = word
        self._current = {"kind": "en_word", "word": word,
                         "phonetic": e.get("phonetic", ""),
                         "meaning": "；".join(e.get("translation") or [])}

        self.body_lay.addWidget(self._word_head(word, e.get("phonetic", "")))
        if e.get("matched_form"):
            self.body_lay.addWidget(self._h(
                f"「{e['matched_form']}」是 {word} 的变形，已按原形给出", 8.6,
                color=self.theme.faint))
        self.body_lay.addSpacing(3)
        self.body_lay.addWidget(hline(self.theme))

        lines = e.get("translation") or []
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 7, 0, 5)
        v.setSpacing(5)
        if lines:
            for line in lines[:6]:
                v.addWidget(self._meaning_row(line))
        else:
            v.addWidget(self._h("词库没有给出中文释义", 9.2, color=self.theme.faint))
        self.body_lay.addWidget(box)

        if e.get("definition"):
            self.body_lay.addWidget(self._h("　".join(e["definition"][:2]), 9.0,
                                            color=self.theme.muted, wrap=True))

        forms = e.get("exchange") or {}
        if forms:
            self.body_lay.addWidget(
                self._chips([f"{k} {v_}" for k, v_ in list(forms.items())[:5]]))

        self.body_lay.addStretch(1)
        self._enable_actions(True, save=True, speak=True, ai=True, copy=True)

    def render_word_ai(self, res: dict, word: str):
        self._clear_body()
        self._speak_word = word
        self._current = {"kind": "en_word", "word": word,
                         "phonetic": res.get("phonetic", ""), "meaning": ""}
        self.body_lay.addWidget(self._word_head(word, res.get("phonetic", ""), badge="AI"))
        self.body_lay.addSpacing(3)
        self.body_lay.addWidget(hline(self.theme))

        if res.get("raw"):
            self.body_lay.addWidget(self._lab(_esc(res["raw"]), html=True))
        else:
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 7, 0, 3)
            v.setSpacing(5)
            for m in res.get("meanings") or []:
                pos = (m.get("pos") or "").strip()
                mean = (m.get("meaning") or "").strip()
                v.addWidget(self._meaning_row(f"{pos} {mean}".strip()))
            self.body_lay.addWidget(box)
            if res.get("example"):
                body = QWidget()
                bl = QVBoxLayout(body)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(3)
                bl.addWidget(self._h(res["example"], 10.0, wrap=True))
                if res.get("example_cn"):
                    bl.addWidget(self._h(res["example_cn"], 9.0, color=self.theme.muted, wrap=True))
                self.body_lay.addWidget(Section("例句", body, self.theme))
            if res.get("memory"):
                body = QWidget()
                bl = QVBoxLayout(body)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.addWidget(self._h(res["memory"], 9.6, wrap=True))
                self.body_lay.addWidget(Section("记忆", body, self.theme))

        self._current["meaning"] = "; ".join(
            f'{m.get("pos", "")} {m.get("meaning", "")}'.strip()
            for m in (res.get("meanings") or [])) or str(res.get("raw", ""))[:300]
        self.body_lay.addStretch(1)
        self._enable_actions(True, save=True, speak=True, ai=False, copy=True)

    # ---------------- 句子 ----------------
    def render_sentence(self, res: dict, text: str):
        self._clear_body()
        self._current = {"kind": "sentence", "text": text,
                         "translation": res.get("translation", "")}
        q = self._h(text[:200], 9.0, color=self.theme.faint, wrap=True)
        q.setStyleSheet(f"color:{self.theme.faint};background:transparent;font-style:italic;")
        self.body_lay.addWidget(q)
        self.body_lay.addSpacing(2)

        if res.get("raw"):
            self.body_lay.addWidget(self._lab(_esc(res["raw"]), html=True))
        else:
            tv = self._h(res.get("translation", "") or "（没有译文）", 12.6, QFont.DemiBold,
                         families=F_DISPLAY, tracking=-0.25, wrap=True)
            self.body_lay.addWidget(tv)
            if res.get("grammar"):
                body = QWidget()
                bl = QVBoxLayout(body)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.addWidget(self._h(res["grammar"], 9.6, wrap=True))
                self.body_lay.addWidget(Section("结构与难点", body, self.theme))
            kws = res.get("keywords") or []
            if kws:
                self.body_lay.addWidget(self._chips(
                    [f"{k.get('word', '')} {k.get('meaning', '')}" for k in kws[:4]]))
            if res.get("usage"):
                body = QWidget()
                bl = QVBoxLayout(body)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.addWidget(self._h(res["usage"], 9.6, wrap=True))
                self.body_lay.addWidget(Section("用法与语气", body, self.theme))

        self.body_lay.addStretch(1)
        self._enable_actions(True, save=False, speak=True, ai=False, copy=True)

    # ---------------- 中 → 英 ----------------
    def render_cn_to_en(self, res: dict):
        self._clear_body()
        cands = res.get("candidates") or []
        ai = res.get("ai") or {}
        self._current = {"kind": "cn_word" if res.get("kind") == "word" else "cn_sentence",
                         "candidates": cands, "ai": ai, "query": res.get("query", ""),
                         "translation": ai.get("translation", "")}

        if ai.get("translation"):
            big = self._h(ai["translation"], 16.5, QFont.DemiBold, families=F_DISPLAY,
                          tracking=-0.3, wrap=True)
            self.body_lay.addWidget(big)
            if ai.get("alternatives"):
                self.body_lay.addWidget(self._h(
                    "也可以说：" + "、".join(ai["alternatives"]), 9.0, color=self.theme.muted, wrap=True))
            if ai.get("note"):
                body = QWidget()
                bl = QVBoxLayout(body)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.addWidget(self._h(ai["note"], 9.6, wrap=True))
                self.body_lay.addWidget(Section("用词提示", body, self.theme))
        elif res.get("ai_error"):
            self.body_lay.addWidget(self._h("AI 翻译没成功：" + str(res["ai_error"]), 9.2,
                                            color=self.theme.danger, wrap=True))

        if cands:
            self.body_lay.addSpacing(6)
            self.body_lay.addWidget(self._h("词典候选", 7.6, QFont.DemiBold,
                                            color=self.theme.faint, tracking=0.7))
            self.body_lay.addSpacing(2)
            for c in cands[:6]:
                trans = "；".join(c.get("translation") or [])[:46]
                row = CandidateRow(c.get("word", ""), trans, self.theme)
                row.clicked.connect(self.lookup_english)
                self._cand_rows.append(row)
                self.body_lay.addWidget(row)
            self._cand_index = 0
            self._cand_rows[0].set_active(True)
        elif res.get("kind") == "word" and not ai.get("translation"):
            self.body_lay.addWidget(self._h(
                "词库没找到对应的英文，点右上角 ✦ 让模型翻。", 9.2, color=self.theme.muted, wrap=True))

        self.body_lay.addStretch(1)
        self._enable_actions(True, save=bool(cands), speak=False,
                             ai=not ai.get("translation"),
                             copy=bool(ai.get("translation") or cands))

    def _move_candidate(self, delta: int):
        if not self._cand_rows:
            return
        if 0 <= self._cand_index < len(self._cand_rows):
            self._cand_rows[self._cand_index].set_active(False)
        self._cand_index = (self._cand_index + delta) % len(self._cand_rows)
        self._cand_rows[self._cand_index].set_active(True)
        self.scroll.ensureWidgetVisible(self._cand_rows[self._cand_index], 0, 40)

    # ---------------- 业务 ----------------
    def _on_text_changed(self, text: str):
        t = text.strip()
        self.dir_label.setText("自动识别方向" if not t
                               else ("中 → 英" if re.search(r"[\u4e00-\u9fa5]", t) else "英 → 中"))

    def _remember(self, text: str):
        text = text.strip()
        if not text:
            return
        self._recent = ([text] + [r for r in self._recent if r != text])[:6]
        self._save_geometry()

    def on_search(self):
        text = self.input.text().strip()
        if not text:
            return
        self._remember(text)
        self._req_id += 1
        rid = self._req_id
        self.render_loading("翻译中")
        self.status.setText("查询中…")
        self._enable_actions(False)

        def work():
            return api("/translate", {"text": text})

        def on_done(res):
            if rid != self._req_id:
                return
            if not res.get("ok"):
                self.render_error(res.get("error") or "翻译失败")
                self.status.setText("失败")
                return
            direction, kind = res.get("direction"), res.get("kind")
            if direction == "en2zh":
                if kind == "sentence":
                    self.render_sentence(res.get("ai") or {}, text)
                    self.status.setText(f"AI · {res.get('ms', 0)}ms")
                elif res.get("entry"):
                    self.render_word_en_zh(res)
                    self.status.setText("离线词库 · 即时")
                elif res.get("ai"):
                    self.render_word_ai(res["ai"], res.get("query", text))
                    self.status.setText("AI · 词库未收录")
                else:
                    self.render_error("没有查到结果")
            else:
                self.render_cn_to_en(res)
                self.status.setText("词典候选 · 即时" if res.get("source") == "dict"
                                    else f"AI · {res.get('ms', 0)}ms")

        def on_fail(msg):
            if rid != self._req_id:
                return
            self.render_error(msg)
            self.status.setText("连接失败")

        t = Task(work, self)
        t.done.connect(on_done)
        t.failed.connect(on_fail)
        keep(t, self._threads)

    def lookup_english(self, word: str):
        self.input.setText(word)
        self.on_search()

    def on_ai(self):
        text = self.input.text().strip()
        if not text:
            return
        self._req_id += 1
        rid = self._req_id
        self.render_loading("本地模型思考中")
        self.status.setText("AI 处理中…")
        self._enable_actions(False)
        is_cn = bool(re.search(r"[\u4e00-\u9fa5]", text))
        word = self._current.get("word") or text

        if is_cn:
            def work():
                return api("/translate", {"text": text, "ai": True})
        else:
            def work():
                return api("/explain", {"text": word, "mode": "word"})

        def on_done(res):
            if rid != self._req_id:
                return
            if not res.get("ok"):
                self.render_error(res.get("error") or "AI 失败")
                self.status.setText("AI 失败")
                return
            if is_cn:
                self.render_cn_to_en(res)
                self.status.setText("AI 翻译完成")
            else:
                self.render_word_ai(res, self._current.get("word") or text)
                self.status.setText("AI 详解完成")

        def on_fail(msg):
            if rid == self._req_id:
                self.render_error(msg)
                self.status.setText("AI 连接失败")

        t = Task(work, self)
        t.done.connect(on_done)
        t.failed.connect(on_fail)
        keep(t, self._threads)

    def on_speak(self):
        word = self._speak_word or self._current.get("word")
        if not word:
            text = self.input.text().strip()
            word = text.split()[0] if text else ""
        if not word:
            return
        t = Task(lambda: api("/speak?w=" + urllib.parse.quote(word)), self)
        t.failed.connect(lambda m: self.status.setText("朗读失败"))
        keep(t, self._threads)

    def on_copy(self):
        cur = self._current
        kind = cur.get("kind", "")
        if kind == "sentence":
            text = cur.get("translation") or cur.get("text", "")
        elif kind.startswith("cn_"):
            ai = cur.get("ai") or {}
            text = ai.get("translation") or "、".join(
                c.get("word", "") for c in (cur.get("candidates") or []))
        else:
            text = f"{cur.get('word', '')} {cur.get('phonetic', '')} {cur.get('meaning', '')}".strip()
        if not text:
            return
        QApplication.clipboard().setText(text)
        self.status.setText("已复制")
        log("复制结果到剪贴板")

    def on_save(self):
        cur = self._current
        kind = cur.get("kind")
        payload = None
        if kind == "en_word":
            payload = {"word": cur.get("word", ""), "phonetic": cur.get("phonetic", ""),
                       "meaning": cur.get("meaning", ""), "context": ""}
        elif kind == "cn_word":
            cands = cur.get("candidates") or []
            if not cands:
                self.status.setText("没有可保存的英文词")
                return
            c = cands[max(0, self._cand_index)] if self._cand_index >= 0 else cands[0]
            payload = {"word": c.get("word", ""), "phonetic": c.get("phonetic", ""),
                       "meaning": "；".join(c.get("translation") or []) or cur.get("query", ""),
                       "context": ""}
        if not payload:
            self.status.setText("这条结果不适合存档")
            return

        self.btn_save.setEnabled(False)
        self.btn_save.setText("保存中…")

        def work():
            return api("/save", payload)

        def on_done(res):
            if res.get("ok"):
                self.btn_save.setText("已存入生词本")
                self.status.setText("卡片后台生成中，几秒后进 Anki")
                QTimer.singleShot(2600, lambda: (self.btn_save.setText("★ 保存单词"),
                                                 self.btn_save.setEnabled(True)))
            else:
                self.btn_save.setText("★ 保存单词")
                self.btn_save.setEnabled(True)
                self.status.setText(res.get("error") or "保存失败")

        def on_fail(msg):
            self.btn_save.setText("★ 保存单词")
            self.btn_save.setEnabled(True)
            self.status.setText(msg)

        t = Task(work, self)
        t.done.connect(on_done)
        t.failed.connect(on_fail)
        keep(t, self._threads)


def _esc(s) -> str:
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _fire(path: str) -> None:
    def run():
        try:
            api(path)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()


# ==========================================================================
# 单实例 / 全局热键
# ==========================================================================
class SingleInstance:
    MUTEX_NAME = "Local\\EdgeEnglishDesktopDict_v1"
    ERROR_ALREADY_EXISTS = 183

    def __init__(self):
        self.sock = None
        self.mutex = None

    def acquire(self) -> bool:
        try:
            kernel32 = ctypes.windll.kernel32
            self.mutex = kernel32.CreateMutexW(None, False, self.MUTEX_NAME)
            if kernel32.GetLastError() == self.ERROR_ALREADY_EXISTS:
                return False
        except Exception:
            pass
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", INSTANCE_PORT))
            s.listen(1)
            self.sock = s
        except OSError:
            try:
                s.close()
            except OSError:
                pass
        return True

    def ping_existing(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=1) as c:
                c.sendall(b"show\n")
            return True
        except OSError:
            return False

    def listen(self, on_show):
        if not self.sock:
            return

        def loop():
            while True:
                try:
                    conn, _ = self.sock.accept()
                except OSError:
                    return
                try:
                    conn.settimeout(1)
                    if conn.recv(16).strip() == b"show":
                        on_show()
                except OSError:
                    pass
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass

        threading.Thread(target=loop, daemon=True).start()


user32 = ctypes.windll.user32
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
VK_E = 0x45
HOTKEY_ID = 0xA1


class HotkeyThread(threading.Thread):
    """独立线程 + 原生消息循环收全局热键（Qt 事件泵不转发 WM_HOTKEY）。"""

    def __init__(self, on_hotkey, vk: int = VK_E, hotkey_id: int = HOTKEY_ID):
        super().__init__(daemon=True, name="ee-hotkey")
        self._cb = on_hotkey
        self.vk = vk
        self.hotkey_id = hotkey_id
        self.ok = False
        self._ready = threading.Event()
        self._stop = False

    def run(self):
        self.ok = bool(user32.RegisterHotKey(
            None, self.hotkey_id, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, self.vk))
        self._ready.set()
        if not self.ok:
            return
        msg = wintypes.MSG()
        while not self._stop:
            if user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                break
            if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                try:
                    self._cb()
                except Exception as e:
                    log(f"热键回调出错: {e}")
        try:
            user32.UnregisterHotKey(None, self.hotkey_id)
        except Exception:
            pass

    def wait_ready(self, timeout=3.0) -> bool:
        self._ready.wait(timeout)
        return self.ok

    def stop(self):
        self._stop = True
        try:
            user32.PostThreadMessageW(self.native_id, 0x0012, 0, 0)
        except Exception:
            pass


# ==========================================================================
# 自测 / 入口
# ==========================================================================
def selftest(app, win) -> None:
    out_dir = os.path.join(ROOT, "logs")
    os.makedirs(out_dir, exist_ok=True)
    shots = [
        ("", "desktop-empty.png", 900, False),
        ("extraordinary", "desktop-en-zh.png", 2500, True),
        ("会议", "desktop-cn-en.png", 2500, True),
        ("The committee decided to postpone the meeting until further notice.",
         "desktop-sentence.png", 14000, True),
    ]

    def grab(name):
        try:
            pix: QPixmap = win.grab()
            path = os.path.join(out_dir, name)
            pix.save(path, "PNG")
            print(f"[selftest] 截图 -> {path} ({pix.width()}x{pix.height()})")
        except Exception as e:
            print(f"[selftest] 截图失败: {e}")

    def step(i):
        if i >= len(shots):
            QTimer.singleShot(400, app.quit)
            return
        text, shot, wait_ms, do_search = shots[i]
        if do_search:
            win.input.setText(text)
            win.on_search()
        QTimer.singleShot(wait_ms, lambda: (grab(shot), step(i + 1)))

    QTimer.singleShot(700, lambda: step(0))


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("EdgeEnglish 桌面词典")

    testing = "--selftest" in sys.argv
    log("=" * 56)
    log(f"启动桌面词典  pid={os.getpid()}  api={API}  selftest={testing}")

    inst = SingleInstance()
    if not testing:
        if not inst.acquire():
            ok = inst.ping_existing()
            log(f"检测到已有实例，已请求唤出窗口（成功={ok}），本次启动退出")
            return 0
        log("本进程是第一个实例")

    win = DesktopDict()

    tray = None
    icon_path = os.path.join(ROOT, "extension", "icons", "icon48.png")
    icon = QIcon(icon_path) if os.path.exists(icon_path) else \
        app.style().standardIcon(QStyle.SP_ComputerIcon)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip("EdgeEnglish 桌面词典（Ctrl+Alt+E 唤起）")
        menu = QMenu()
        act_show = QAction("显示 / 隐藏", menu)
        act_show.triggered.connect(
            lambda: win.hide_to_tray("托盘菜单") if win.isVisible() else win.show_and_focus())
        act_pin = QAction("置顶", menu)
        act_pin.triggered.connect(win.toggle_pin)
        act_vocab = QAction("打开生词本", menu)
        act_vocab.triggered.connect(lambda: _fire("/open-file"))
        act_folder = QAction("打开 anki 文件夹", menu)
        act_folder.triggered.connect(lambda: _fire("/open-anki-folder"))
        act_quit = QAction("退出", menu)
        act_quit.triggered.connect(app.quit)
        menu.addAction(act_show)
        menu.addAction(act_pin)
        menu.addSeparator()
        menu.addAction(act_vocab)
        menu.addAction(act_folder)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: win.show_and_focus()
            if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        tray.show()
        win._tray = tray
        log("托盘图标已创建")

    hk_thread = HotkeyThread(lambda: win.show_requested.emit())
    hk_thread.start()
    if hk_thread.wait_ready():
        log("已注册全局热键 Ctrl+Alt+E（独立线程）")
    else:
        win.head_hint.setText("热键占用")
        log("全局热键 Ctrl+Alt+E 注册失败（被占用）")
    app.aboutToQuit.connect(lambda: hk_thread.stop())

    inst.listen(lambda: win.show_requested.emit())

    win.show_and_focus()
    if testing:
        selftest(app, win)
    code = app.exec()
    log(f"退出（code={code}）")
    return code


if __name__ == "__main__":
    sys.exit(main())

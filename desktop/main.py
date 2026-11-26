# -*- coding: utf-8 -*-
"""
EdgeEnglish 桌面词典窗
======================

一个常驻置顶的小窗：输入中文出英文、输入英文出中文，
释义 / AI 讲解 / 保存到生词本 / 生成 Anki 卡片，全部复用插件那套后端。

    python desktop/main.py

设计要点
--------
* 无边框 + 半透明 + 圆角 + 置顶，和浏览器插件同一个视觉语言
* 关闭按钮 = 收进托盘（不退出）；托盘图标点一下再弹出来
* 全局快捷键 Ctrl+Alt+E：任何界面下都能唤起并聚焦输入框
* 窗口位置会记住；重复双击快捷方式不会开第二个
"""
from __future__ import annotations

import ctypes
import json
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
    """没有控制台时（pythonw）也能让用户看到错误。"""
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
        "请在项目目录执行下面这条命令安装：\n\n"
        "python -m pip install --target server\\vendor "
        "-i https://pypi.tuna.tsinghua.edu.cn/simple PySide6-Essentials\n\n"
        "装完再双击桌面图标即可。"
    )

from PySide6.QtCore import (  # noqa: E402
    QAbstractNativeEventFilter, QEvent, QPoint, QRect, QRectF, Qt, QThread, QTimer, Signal,
)
from PySide6.QtGui import (  # noqa: E402
    QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit,
    QMenu, QPushButton, QScrollArea, QStyle, QSystemTrayIcon, QVBoxLayout, QWidget,
)

API = os.environ.get("EE_API", "http://127.0.0.1:8766")
INSTANCE_PORT = 8767
LOG_PATH = os.environ.get("EE_LOG") or os.path.join(ROOT, "logs", "desktop.log")


def log(msg: str) -> None:
    """桌面窗自己的日志，出问题时先看 logs/desktop.log。"""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

# ---------------- 视觉常量（和浏览器插件保持一致） ----------------
C_BG = QColor(255, 255, 255, 216)          # rgba(255,255,255,.85)
C_BORDER = QColor(255, 255, 255, 205)
C_SHADOW = QColor(15, 23, 42, 60)
C_TEXT = "#1e2430"
C_WORD = "#14418c"
C_MUTED = "#6b7688"
C_ACCENT = "#2563eb"
C_OK = "#16a34a"
C_ERR = "#b42318"
FONT_FAMILY = '"Segoe UI","Microsoft YaHei","PingFang SC",Arial'

WIN_W = 440
WIN_H = 400


# ==========================================================================
# 与后端通信
# ==========================================================================
class ApiError(RuntimeError):
    pass


def api(path: str, payload=None, timeout: int = 180, method: str | None = None):
    url = API + path
    if payload is None and method is None:
        req = urllib.request.Request(url, method="GET")
    else:
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"},
            method=method or "POST",
        )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as e:
        raise ApiError("本地服务没启动。请先双击「后台静默启动.vbs」再试。") from e
    except Exception as e:
        raise ApiError(str(e)) from e


class Task(QThread):
    """把一次网络请求放到后台线程，避免卡界面。"""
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
    """持有线程引用，防止被 GC；结束后自动清理。"""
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
# Windows 原生小工具
# ==========================================================================
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
VK_E = 0x45
HOTKEY_ID = 0xA1


class HotkeyThread(threading.Thread):
    """在独立线程里跑原生 Win32 消息循环来接收全局热键。

    为什么不用 Qt 的 nativeEventFilter：实测把 hotkey 注册到线程队列或
    窗口句柄上，Qt 的事件泵都不一定把 WM_HOTKEY 转给我们；而自己在这个
    线程里 GetMessage 是 100% 能收到的标准做法。
    """

    def __init__(self, on_hotkey, vk: int = VK_E, hotkey_id: int = HOTKEY_ID):
        super().__init__(daemon=True, name="ee-hotkey")
        self._cb = on_hotkey
        self.vk = vk
        self.hotkey_id = hotkey_id
        self.ok = False
        self._ready = threading.Event()
        self._stop = False

    def run(self):
        self.ok = bool(
            user32.RegisterHotKey(None, self.hotkey_id,
                                  MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, self.vk)
        )
        self._ready.set()
        if not self.ok:
            return
        msg = wintypes.MSG()
        while not self._stop:
            got = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if got <= 0:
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
            user32.PostThreadMessageW(self.native_id, 0x0012, 0, 0)  # WM_QUIT
        except Exception:
            pass


class HotkeyFilter(QAbstractNativeEventFilter):
    """备用：万一热键被投递到 Qt 窗口，也能兜住。"""

    def __init__(self, on_hotkey):
        super().__init__()
        self._cb = on_hotkey

    def nativeEventFilter(self, event_type, message):
        try:
            if event_type == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._cb()
                    return True, 0
        except Exception:
            pass
        return False, 0


class SingleInstance:
    """单实例保护。

    Windows 上不能用「绑定同一端口」来判断（SO_REUSEADDR 允许重复绑定），
    所以用命名互斥量；TCP 只用来把已有窗口唤到前面。
    """

    MUTEX_NAME = "Local\\EdgeEnglishDesktopDict_v1"
    ERROR_ALREADY_EXISTS = 183

    def __init__(self):
        self.sock = None
        self.mutex = None
        self.first = False

    def acquire(self) -> bool:
        # 1) 命名互斥量：第一个创建成功的才是"第一个实例"
        try:
            kernel32 = ctypes.windll.kernel32
            self.mutex = kernel32.CreateMutexW(None, False, self.MUTEX_NAME)
            last_err = kernel32.GetLastError()
            if last_err == self.ERROR_ALREADY_EXISTS:
                return False
        except Exception:
            pass

        # 2) 起一个本地 TCP，供后续实例"唤出窗口"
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
        self.first = True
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
                    data = conn.recv(16)
                    if data.strip() == b"show":
                        on_show()
                except OSError:
                    pass
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass

        threading.Thread(target=loop, daemon=True).start()


# ==========================================================================
# 无边框圆角面板
# ==========================================================================
class RoundFrame(QFrame):
    RADIUS = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")

    def paintEvent(self, ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self.RADIUS, self.RADIUS)
        p.fillPath(path, C_BG)
        pen = QPen(C_BORDER, 1)
        p.setPen(pen)
        p.drawPath(path)


def mk_shadow(widget, blur=34, dy=10):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setColor(C_SHADOW)
    eff.setOffset(0, dy)
    widget.setGraphicsEffect(eff)
    return eff


# ==========================================================================
# 主窗口
# ==========================================================================
QSS = f"""
QWidget {{
    font-family: {FONT_FAMILY};
    font-size: 13.5px;
    color: {C_TEXT};
}}
QLineEdit {{
    background: rgba(255,255,255,0.75);
    border: 1px solid rgba(0,0,0,0.10);
    border-radius: 10px;
    padding: 7px 10px;
    selection-background-color: #2563eb;
}}
QLineEdit:focus {{
    background: #ffffff;
    border-color: {C_ACCENT};
}}
QPushButton {{
    background: rgba(255,255,255,0.85);
    border: 1px solid rgba(0,0,0,0.10);
    border-radius: 9px;
    padding: 5px 11px;
    color: #2b3446;
}}
QPushButton:hover {{ background: #ffffff; }}
QPushButton:pressed {{ background: #eef2f8; }}
QPushButton:disabled {{ color: #9aa3b2; }}
QPushButton#primary {{
    background: {C_ACCENT}; border-color: {C_ACCENT}; color: #ffffff; font-weight: 600;
}}
QPushButton#primary:hover {{ background: #1d4ed8; }}
QPushButton#ghost {{
    background: transparent; border: none; color: #5b6472; padding: 2px 6px; font-size: 15px;
}}
QPushButton#ghost:hover {{ background: rgba(0,0,0,0.06); border-radius: 7px; }}
QPushButton#cand {{
    text-align: left; padding: 6px 10px; border-radius: 9px;
    background: rgba(37,99,235,0.07); border: 1px solid rgba(37,99,235,0.16);
    color: #1f3f7a;
}}
QPushButton#cand:hover {{ background: rgba(37,99,235,0.14); }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px 0; }}
QScrollBar::handle:vertical {{ background: rgba(0,0,0,0.18); border-radius: 4px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QLabel#word {{ font-size: 21px; font-weight: 700; color: {C_WORD}; }}
QLabel#phon {{ font-size: 12.5px; color: {C_MUTED}; }}
QLabel#hint {{ font-size: 11.5px; color: #98a2b3; }}
QLabel#dir {{ font-size: 11.5px; color: {C_MUTED}; }}
"""


class DesktopDict(QWidget):
    # 跨线程唤起窗口：网络监听线程里只能 emit 信号，不能直接碰 GUI
    show_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("EdgeEnglish 桌面词典")
        icon_path = os.path.join(ROOT, "extension", "icons", "icon48.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.setStyleSheet(QSS)

        self._threads: list[Task] = []
        self._req_id = 0
        self._current: dict = {}
        self._drag_from: QPoint | None = None

        self._build_ui()
        self._restore_geometry()
        self.show_requested.connect(self.show_and_focus)
        log(f"窗口创建完成，位置 ({self.x()},{self.y()}) 尺寸 {self.width()}x{self.height()}")

    # ---------------- UI ----------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)

        self.frame = RoundFrame(self)
        mk_shadow(self.frame)
        outer.addWidget(self.frame)

        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)

        # 标题栏
        head = QHBoxLayout()
        head.setSpacing(6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color:{C_ACCENT};font-size:11px;")
        title = QLabel("桌面词典")
        title.setStyleSheet("font-weight:700;font-size:14px;letter-spacing:.3px;")
        self.head_hint = QLabel("Ctrl+Alt+E")
        self.head_hint.setObjectName("hint")
        btn_hide = QPushButton("─")
        btn_hide.setObjectName("ghost")
        btn_hide.setToolTip("收进托盘")
        btn_hide.clicked.connect(lambda: self.hide_to_tray("点最小化"))
        btn_close = QPushButton("✕")
        btn_close.setObjectName("ghost")
        btn_close.setToolTip("收进托盘（不会退出程序）")
        btn_close.clicked.connect(lambda: self.hide_to_tray("点关闭"))
        head.addWidget(self.dot)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.head_hint)
        head.addWidget(btn_hide)
        head.addWidget(btn_close)
        lay.addLayout(head)

        # 搜索行
        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setPlaceholderText("输入中文或英文，回车翻译…")
        self.input.returnPressed.connect(self.on_search)
        self.input.textChanged.connect(self._on_text_changed)
        self.btn_search = QPushButton("翻译")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(self.on_search)
        row.addWidget(self.input, 1)
        row.addWidget(self.btn_search)
        lay.addLayout(row)

        # 方向提示行
        bar = QHBoxLayout()
        self.dir_label = QLabel("自动识别方向")
        self.dir_label.setObjectName("dir")
        self.btn_ai = QPushButton("🤖 AI")
        self.btn_ai.setToolTip("让本地模型给出更地道的翻译/讲解")
        self.btn_ai.clicked.connect(self.on_ai)
        self.btn_ai.setEnabled(False)
        self.btn_speak = QPushButton("🔊")
        self.btn_speak.setToolTip("朗读")
        self.btn_speak.clicked.connect(self.on_speak)
        self.btn_speak.setEnabled(False)
        bar.addWidget(self.dir_label)
        bar.addStretch(1)
        bar.addWidget(self.btn_ai)
        bar.addWidget(self.btn_speak)
        lay.addLayout(bar)

        # 结果区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 2, 2, 2)
        self.body_lay.setSpacing(6)
        self.body_lay.addStretch(1)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

        # 底部
        foot = QHBoxLayout()
        self.btn_save = QPushButton("⭐ 保存单词")
        self.btn_save.setObjectName("primary")
        self.btn_save.clicked.connect(self.on_save)
        self.btn_save.setEnabled(False)
        self.status = QLabel("就绪")
        self.status.setObjectName("hint")
        foot.addWidget(self.btn_save)
        foot.addStretch(1)
        foot.addWidget(self.status)
        lay.addLayout(foot)

        self.input.setFocus()

    # ---------------- 拖动 ----------------
    def mousePressEvent(self, ev):  # noqa: N802
        if ev.button() == Qt.LeftButton:
            self._drag_from = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
            ev.accept()

    def mouseMoveEvent(self, ev):  # noqa: N802
        if self._drag_from is not None and ev.buttons() & Qt.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag_from)
            ev.accept()

    def mouseReleaseEvent(self, ev):  # noqa: N802
        self._drag_from = None
        self._save_geometry()
        ev.accept()

    # ---------------- 位置记忆 ----------------
    def _settings_file(self) -> str:
        d = os.path.join(os.environ.get("APPDATA") or ROOT, "EdgeEnglish")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "desktop.json")

    def _restore_geometry(self):
        x = y = None
        try:
            with open(self._settings_file(), "r", encoding="utf-8") as f:
                cfg = json.load(f)
            x, y = cfg.get("x"), cfg.get("y")
        except Exception:
            pass
        screen = QApplication.primaryScreen().availableGeometry()
        if x is None or y is None:
            x = screen.right() - WIN_W - 40
            y = screen.top() + 120
        x = max(screen.left(), min(int(x), screen.right() - WIN_W))
        y = max(screen.top(), min(int(y), screen.bottom() - 120))
        self.setGeometry(QRect(int(x), int(y), WIN_W, WIN_H))

    def _save_geometry(self):
        try:
            with open(self._settings_file(), "w", encoding="utf-8") as f:
                json.dump({"x": self.x(), "y": self.y()}, f)
        except Exception:
            pass

    # ---------------- 显示/隐藏 ----------------
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    HWND_TOPMOST = -1

    def show_and_focus(self):
        """把窗口显示出来并置顶（多重保险，防止出现"窗口在但看不见"）。"""
        try:
            # 先取消最小化，再 showNormal，最后再 show 一次
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized | Qt.WindowActive)
            self.showNormal()
            self.show()
            self.raise_()
            self.activateWindow()
            # 直接调 Win32 强制置顶并显示，绕过某些环境下 Qt 的延迟
            user32.SetWindowPos(
                int(self.winId()), self.HWND_TOPMOST, 0, 0, 0, 0,
                self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_SHOWWINDOW,
            )
        except Exception as e:
            log(f"show_and_focus 出错: {e}")
        self.input.setFocus()
        self.input.selectAll()
        log(f"显示窗口 ({self.x()},{self.y()}) 可见={self.isVisible()}")

    def hide_to_tray(self, reason: str = "手动"):
        self._save_geometry()
        self.hide()
        log(f"隐藏到托盘（{reason}）")
        tray = getattr(self, "_tray", None)
        if tray and not getattr(self, "_tray_tip_shown", False):
            self._tray_tip_shown = True
            try:
                tray.showMessage(
                    "桌面词典还在运行",
                    "窗口已收进托盘；按 Ctrl+Alt+E 或点托盘图标可重新打开。",
                    QSystemTrayIcon.Information, 3500,
                )
            except Exception:
                pass

    def keyPressEvent(self, ev):  # noqa: N802
        if ev.key() == Qt.Key_Escape:
            self.hide_to_tray("按了 Esc")
            return
        super().keyPressEvent(ev)

    # ---------------- 结果区渲染 ----------------
    def _clear_body(self):
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _label(self, html_text: str, name: str | None = None, wrap=True) -> QLabel:
        lab = QLabel(html_text)
        lab.setTextFormat(Qt.RichText)
        lab.setWordWrap(wrap)
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if name:
            lab.setObjectName(name)
        return lab

    def _section(self, title: str, html_text: str) -> QWidget:
        box = QFrame()
        box.setStyleSheet(
            "background: rgba(0,0,0,0.035); border-radius: 10px;"
        )
        v = QVBoxLayout(box)
        v.setContentsMargins(9, 7, 9, 8)
        v.setSpacing(3)
        t = QLabel(title.upper())
        t.setStyleSheet("font-size:11px;font-weight:700;letter-spacing:.5px;color:#8b95a7;")
        v.addWidget(t)
        v.addWidget(self._label(html_text))
        return box

    def _spacer(self):
        self.body_lay.addStretch(1)

    def render_loading(self, text="查询中…"):
        self._clear_body()
        lab = self._label(f'<span style="color:{C_MUTED}">⏳ {text}</span>')
        self.body_lay.addWidget(lab)
        self.body_lay.addStretch(1)

    def render_error(self, msg: str):
        self._clear_body()
        self.body_lay.addWidget(self._label(f'<span style="color:{C_ERR}">{msg}</span>'))
        self.body_lay.addStretch(1)

    def render_word_en_zh(self, res: dict):
        e = res.get("entry") or {}
        self._clear_body()
        self._current = {"kind": "en_word", "word": e.get("word", res.get("query", "")),
                         "phonetic": e.get("phonetic", ""), "meaning": ""}

        head = QHBoxLayout()
        w = self._label(f'<span style="font-size:21px;font-weight:700;color:{C_WORD}">'
                        f'{_esc(e.get("word", ""))}</span>')
        head.addWidget(w)
        if e.get("phonetic"):
            p = self._label(f'<span style="color:{C_MUTED};font-size:12.5px">'
                            f'{_esc(e["phonetic"])}</span>')
            head.addWidget(p)
        head.addStretch(1)
        holder = QWidget()
        holder.setLayout(head)
        self.body_lay.addWidget(holder)

        lines = []
        for line in e.get("translation") or []:
            lines.append(_pos_html(line))
        if lines:
            self.body_lay.addWidget(self._label("<br>".join(lines)))
        else:
            self.body_lay.addWidget(self._label('<span style="color:#8b95a7">词库没有中文释义</span>'))

        if e.get("definition"):
            self.body_lay.addWidget(self._label(
                '<span style="color:#64708a;font-size:12.5px">'
                + "<br>".join(_esc(d) for d in e["definition"][:2]) + "</span>"))

        forms = e.get("exchange") or {}
        if forms:
            chips = " ".join(
                f'<span style="background:rgba(37,99,235,.10);color:#2b57a8;'
                f'border-radius:6px;padding:1px 6px;">{_esc(k)} {_esc(v)}</span>'
                for k, v in list(forms.items())[:5]
            )
            self.body_lay.addWidget(self._label(chips))

        if e.get("matched_form"):
            self.body_lay.addWidget(self._label(
                f'<span style="color:{C_MUTED};font-size:12px">'
                f'「{_esc(e["matched_form"])}」是 {_esc(e.get("word", ""))} 的变形，已按原形给出</span>'))

        self._current["meaning"] = "；".join(e.get("translation") or [])
        self.body_lay.addStretch(1)
        self._enable_actions(True, save=True, speak=True, ai=True)

    def render_word_ai(self, res: dict, word: str):
        self._clear_body()
        self._current = {"kind": "en_word", "word": word,
                         "phonetic": res.get("phonetic", ""), "meaning": ""}
        head = QHBoxLayout()
        head.addWidget(self._label(
            f'<span style="font-size:21px;font-weight:700;color:{C_WORD}">{_esc(word)}</span>'))
        if res.get("phonetic"):
            head.addWidget(self._label(
                f'<span style="color:{C_MUTED};font-size:12.5px">{_esc(res["phonetic"])}</span>'))
        head.addStretch(1)
        holder = QWidget()
        holder.setLayout(head)
        self.body_lay.addWidget(holder)

        if res.get("raw"):
            self.body_lay.addWidget(self._label(_esc(res["raw"])))
        else:
            lines = []
            for m in res.get("meanings") or []:
                pos = _esc(m.get("pos", ""))
                mean = _esc(m.get("meaning", ""))
                lines.append(
                    f'<span style="color:{C_ACCENT};font-style:italic;font-weight:600">{pos}</span> {mean}'
                    if pos else mean)
            if lines:
                self.body_lay.addWidget(self._label("<br>".join(lines)))
            if res.get("example"):
                self.body_lay.addWidget(self._section(
                    "例句",
                    _esc(res["example"])
                    + (f'<br><span style="color:{C_MUTED};font-size:12.5px">{_esc(res.get("example_cn", ""))}</span>'
                       if res.get("example_cn") else "")))
            if res.get("memory"):
                self.body_lay.addWidget(self._section("记忆", _esc(res["memory"])))
        self._current["meaning"] = "; ".join(
            f'{m.get("pos", "")} {m.get("meaning", "")}'.strip() for m in (res.get("meanings") or [])
        ) or str(res.get("raw", ""))[:300]
        self.body_lay.addStretch(1)
        self._enable_actions(True, save=True, speak=True, ai=False)

    def render_sentence(self, res: dict, text: str):
        self._clear_body()
        self._current = {"kind": "sentence", "text": text}
        self.body_lay.addWidget(self._label(
            f'<span style="font-size:12.5px;color:{C_MUTED}">{_esc(text[:180])}</span>'))
        if res.get("raw"):
            self.body_lay.addWidget(self._label(_esc(res["raw"])))
        else:
            self.body_lay.addWidget(self._section("译文", _esc(res.get("translation", "")) or "（无）"))
            if res.get("grammar"):
                self.body_lay.addWidget(self._section("结构与难点", _esc(res["grammar"])))
            kws = res.get("keywords") or []
            if kws:
                html = "<br>".join(
                    f'<b style="color:{C_ACCENT}">{_esc(k.get("word", ""))}</b> {_esc(k.get("meaning", ""))}'
                    for k in kws[:5])
                self.body_lay.addWidget(self._section("重点词汇", html))
            if res.get("usage"):
                self.body_lay.addWidget(self._section("用法与语气", _esc(res["usage"])))
        self.body_lay.addStretch(1)
        self._enable_actions(True, save=False, speak=True, ai=False)

    def render_cn_to_en(self, res: dict):
        self._clear_body()
        cands = res.get("candidates") or []
        ai = res.get("ai") or {}
        self._current = {"kind": "cn_word" if res.get("kind") == "word" else "cn_sentence",
                         "candidates": cands, "ai": ai, "query": res.get("query", "")}

        if ai.get("translation"):
            html = f'<span style="font-size:19px;font-weight:700;color:{C_WORD}">{_esc(ai["translation"])}</span>'
            if ai.get("alternatives"):
                html += ('<br><span style="color:%s;font-size:12.5px">也可以说：%s</span>'
                         % (C_MUTED, "、".join(_esc(a) for a in ai["alternatives"])))
            self.body_lay.addWidget(self._label(html))
            if ai.get("note"):
                self.body_lay.addWidget(self._section("用词提示", _esc(ai["note"])))
        elif res.get("ai_error"):
            self.body_lay.addWidget(self._label(
                f'<span style="color:{C_ERR}">AI 翻译没成功：{_esc(res["ai_error"])}</span>'))

        if cands:
            self.body_lay.addWidget(self._label(
                f'<span style="font-size:11px;font-weight:700;letter-spacing:.5px;color:#8b95a7">'
                f'词典候选（点击查看详情）</span>'))
            for c in cands[:6]:
                trans = "；".join(c.get("translation") or [])[:52]
                btn = QPushButton(f'{c.get("word", "")}   {trans}')
                btn.setObjectName("cand")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, w=c.get("word", ""): self.lookup_english(w))
                self.body_lay.addWidget(btn)
        elif res.get("kind") == "word" and not ai:
            self.body_lay.addWidget(self._label(
                f'<span style="color:{C_MUTED}">词库没找到对应的英文，点右上角「🤖 AI」让模型翻。</span>'))

        if not cands and not ai.get("translation") and not res.get("ai_error"):
            self.body_lay.addWidget(self._label(
                f'<span style="color:{C_MUTED}">没有结果，换个说法试试。</span>'))

        self.body_lay.addStretch(1)
        self._enable_actions(True, save=bool(cands), speak=False, ai=not ai)

    def _enable_actions(self, any_result: bool, save=False, speak=False, ai=False):
        self.btn_save.setEnabled(save)
        self.btn_speak.setEnabled(speak)
        self.btn_ai.setEnabled(ai)

    # ---------------- 业务 ----------------
    def _on_text_changed(self, text: str):
        t = text.strip()
        if not t:
            self.dir_label.setText("自动识别方向")
            return
        has_cn = bool(re.search(r"[\u4e00-\u9fa5]", t))
        self.dir_label.setText("中 → 英" if has_cn else "英 → 中")

    def on_search(self):
        text = self.input.text().strip()
        if not text:
            return
        self._req_id += 1
        rid = self._req_id
        self.render_loading("翻译中…")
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
            direction = res.get("direction")
            kind = res.get("kind")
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
                src = res.get("source")
                self.status.setText("词典候选 · 即时" if src == "dict" else f"AI · {res.get('ms', 0)}ms")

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
        """点中文候选词 → 查这个英文词的中文释义。"""
        self.input.setText(word)
        self.on_search()

    def on_ai(self):
        """让模型补充：英文词详解 / 中文更地道的英译。"""
        cur = self._current
        text = self.input.text().strip()
        if not text:
            return
        self._req_id += 1
        rid = self._req_id
        self.render_loading("本地模型思考中…（3-8 秒）")
        self.status.setText("AI 处理中…")
        self._enable_actions(False)
        is_cn = bool(re.search(r"[\u4e00-\u9fa5]", text))

        if is_cn:
            def work():
                return api("/translate", {"text": text, "ai": True})
        else:
            word = cur.get("word") or text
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
                self.render_word_ai(res, cur.get("word") or text)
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
        cur = self._current
        word = cur.get("word")
        if not word:
            text = self.input.text().strip()
            word = text.split()[0] if text else ""
        if not word:
            return
        t = Task(lambda: api(f"/speak?w={urllib.parse.quote(word)}"), self)
        t.failed.connect(lambda m: self.status.setText("朗读失败"))
        keep(t, self._threads)

    def on_save(self):
        cur = self._current
        kind = cur.get("kind")
        payload = None

        if kind == "en_word":
            payload = {
                "word": cur.get("word", ""),
                "phonetic": cur.get("phonetic", ""),
                "meaning": cur.get("meaning", ""),
                "context": "",
            }
        elif kind == "cn_word":
            cands = cur.get("candidates") or []
            if not cands:
                self.status.setText("没有可保存的英文词")
                return
            c = cands[0]
            payload = {
                "word": c.get("word", ""),
                "phonetic": c.get("phonetic", ""),
                "meaning": "；".join(c.get("translation") or []) or cur.get("query", ""),
                "context": "",
            }
        if not payload:
            self.status.setText("这条结果不适合存档")
            return

        self.btn_save.setEnabled(False)
        self.btn_save.setText("保存中…")

        def work():
            return api("/save", payload)

        def on_done(res):
            if res.get("ok"):
                self.btn_save.setText("✓ 已存入生词本")
                self.status.setText("卡片后台生成中，几秒后进 Anki")
                QTimer.singleShot(2600, lambda: (self.btn_save.setText("⭐ 保存单词"),
                                                 self.btn_save.setEnabled(True)))
            else:
                self.btn_save.setText("⭐ 保存单词")
                self.btn_save.setEnabled(True)
                self.status.setText(res.get("error") or "保存失败")

        def on_fail(msg):
            self.btn_save.setText("⭐ 保存单词")
            self.btn_save.setEnabled(True)
            self.status.setText(msg)

        t = Task(work, self)
        t.done.connect(on_done)
        t.failed.connect(on_fail)
        keep(t, self._threads)


def _esc(s) -> str:
    return (str(s or "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _fire(path: str) -> None:
    """后台发一个不关心返回值的请求（托盘菜单用）。"""
    def run():
        try:
            api(path)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()


def _pos_html(line: str) -> str:
    import re as _re
    m = _re.match(r"^([a-z]{1,6}\.\s*(?:&\s*[a-z]{1,6}\.\s*)?)(.+)$", line, _re.I)
    if m:
        return (f'<span style="color:{C_ACCENT};font-style:italic;font-weight:600">'
                f'{_esc(m.group(1).strip())}</span> {_esc(m.group(2).strip())}')
    return _esc(line)


# ==========================================================================
# 入口
# ==========================================================================
def selftest(app, win) -> None:
    """自测：自动查几个词并截图，然后退出。用于开发验证和生成文档图片。"""
    out_dir = os.path.join(ROOT, "logs")
    os.makedirs(out_dir, exist_ok=True)
    shots = [
        ("apple", "desktop-en-zh.png", 2200),
        ("会议", "desktop-cn-en.png", 2200),
        ("The committee decided to postpone the meeting until further notice.", "desktop-sentence.png", 14000),
    ]

    def grab(name):
        try:
            pix: QPixmap = win.grab()
            path = os.path.join(out_dir, name)
            pix.save(path, "PNG")
            print(f"[selftest] 截图 -> {path} ({pix.width()}x{pix.height()})")
        except Exception as e:
            print(f"[selftest] 截图失败: {e}")

    delay = 600

    def step(i):
        if i >= len(shots):
            QTimer.singleShot(400, app.quit)
            return
        text, shot, wait_ms = shots[i]
        win.input.setText(text)
        win.on_search()
        QTimer.singleShot(wait_ms, lambda: (grab(shot), step(i + 1)))

    QTimer.singleShot(delay, lambda: step(0))


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("EdgeEnglish 桌面词典")

    testing = "--selftest" in sys.argv
    log("=" * 50)
    log(f"启动桌面词典  pid={os.getpid()}  api={API}  selftest={testing}")

    # 单实例：已经有窗口就把它唤出来，然后退出（自测模式跳过，方便并发跑）
    inst = SingleInstance()
    if not testing:
        if not inst.acquire():
            ok = inst.ping_existing()
            log(f"检测到已有实例，已请求唤出窗口（成功={ok}），本次启动退出")
            return 0
        log("本进程是第一个实例")

    win = DesktopDict()

    # 托盘
    tray = None
    icon_path = os.path.join(ROOT, "extension", "icons", "icon48.png")
    icon = QIcon(icon_path) if os.path.exists(icon_path) else app.style().standardIcon(QStyle.SP_ComputerIcon)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip("EdgeEnglish 桌面词典（Ctrl+Alt+E 唤起）")
        menu = QMenu()
        act_show = QAction("显示 / 隐藏", menu)
        act_show.triggered.connect(lambda: win.hide_to_tray("托盘菜单") if win.isVisible() else win.show_and_focus())
        act_vocab = QAction("打开生词本", menu)
        act_vocab.triggered.connect(lambda: _fire("/open-file"))
        act_folder = QAction("打开 anki 文件夹", menu)
        act_folder.triggered.connect(lambda: _fire("/open-anki-folder"))
        act_quit = QAction("退出", menu)
        act_quit.triggered.connect(app.quit)
        menu.addAction(act_show)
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
    else:
        log("系统托盘不可用（窗口只能靠热键/快捷方式唤起）")

    # 全局快捷键：独立线程原生消息循环（Qt 事件泵不一定会转发 WM_HOTKEY）
    hk_thread = HotkeyThread(lambda: win.show_requested.emit())
    hk_thread.start()
    if hk_thread.wait_ready():
        win.head_hint.setText("Ctrl+Alt+E")
        log("已注册全局热键 Ctrl+Alt+E（独立线程）")
    else:
        win.head_hint.setText("热键被占用")
        log("全局热键 Ctrl+Alt+E 注册失败（被其它软件占用）")
    # 备用通道
    app.installNativeEventFilter(HotkeyFilter(lambda: win.show_requested.emit()))

    def _cleanup_hotkey():
        try:
            hk_thread.stop()
        except Exception:
            pass

    app.aboutToQuit.connect(_cleanup_hotkey)

    # 第二个实例启动时，由网络线程 emit 信号，Qt 会排队到主线程执行
    inst.listen(lambda: win.show_requested.emit())

    win.show_and_focus()
    if testing:
        selftest(app, win)
    code = app.exec()
    log(f"退出（code={code}）")
    return code


if __name__ == "__main__":
    sys.exit(main())

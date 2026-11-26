# -*- coding: utf-8 -*-
"""
对比两种热键注册方式，找出 Qt 里可靠的那一种。

  A) RegisterHotKey(hWnd=None)   → 消息投到线程队列（实测 Qt 收不到）
  B) RegisterHotKey(hWnd=窗口句柄) → 消息进窗口过程（Qt 应该能收到）
  C) 独立线程 + 原生 GetMessage 循环 → 最可靠，不依赖 Qt
"""
import ctypes
import io
import os
import sys
import threading
import time
from ctypes import wintypes

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server", "vendor"))

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
VK_J, VK_K = 0x4A, 0x4B
WM_HOTKEY = 0x0312

hits_a, hits_b, hits_c = [], [], []


class F(QAbstractNativeEventFilter):
    def nativeEventFilter(self, event_type, message):
        try:
            if event_type == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    print(f"  >>> Qt 过滤器收到 WM_HOTKEY id={msg.wParam} hwnd={msg.hwnd}")
                    hits_b.append(msg.wParam)
                    return True, 0
        except Exception:
            pass
        return False, 0


KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 24)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", U)]


def send(vk, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, 0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def send_combo(vk):
    send(0x11); send(0x12); send(vk)
    time.sleep(0.05)
    send(vk, True); send(0x12, True); send(0x11, True)


# ---------- C) 独立线程 + 原生消息循环 ----------
class NativeHotkeyThread(threading.Thread):
    def __init__(self, vk, hid, on_hit):
        super().__init__(daemon=True)
        self.vk, self.hid, self.on_hit = vk, hid, on_hit
        self.tid = None
        self.ready = threading.Event()

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        ok = user32.RegisterHotKey(None, self.hid, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, self.vk)
        print(f"  [C] 线程 {self.tid} RegisterHotKey -> {ok}")
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == self.hid:
                print(f"  >>> [C] 原生线程收到 WM_HOTKEY id={msg.wParam}")
                self.on_hit()
        user32.UnregisterHotKey(None, self.hid)


app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle("hotkey-test")
w.resize(200, 120)
w.show()

hk_thread = NativeHotkeyThread(VK_K, 0xC1, lambda: hits_c.append(1))
hk_thread.start()
hk_thread.ready.wait(2)

app.installNativeEventFilter(F())


def stage1():
    print("\n=== A 方式：None（线程队列） ===")
    ok = user32.RegisterHotKey(None, 0xB1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_J)
    print("RegisterHotKey(None) ->", ok)
    send_combo(VK_J)


def stage2():
    print("\n=== B 方式：挂到窗口句柄 ===")
    user32.UnregisterHotKey(None, 0xB1)
    hwnd = int(w.winId())
    ok = user32.RegisterHotKey(hwnd, 0xB3, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_J)
    print(f"RegisterHotKey(hwnd={hwnd}) -> {ok}")
    send_combo(VK_J)


def stage3():
    print("\n=== C 方式：独立线程（Ctrl+Alt+K） ===")
    send_combo(VK_K)


def done():
    print("\n---------------- 结果 ----------------")
    print("A（线程队列，Qt 过滤器）:", len(hits_a), "次")
    print("B（窗口句柄，Qt 过滤器）:", len(hits_b), "次")
    print("C（独立原生线程）:", len(hits_c), "次")
    best = []
    if hits_b:
        best.append("B")
    if hits_c:
        best.append("C")
    print("可用方案:", ", ".join(best) if best else "都不可用（可能是 SendInput 不触发热键）")
    app.quit()


QTimer.singleShot(1200, stage1)
QTimer.singleShot(2600, stage2)
QTimer.singleShot(4000, stage3)
QTimer.singleShot(6200, done)
app.exec()

user32.UnregisterHotKey(int(w.winId()), 0xB3)

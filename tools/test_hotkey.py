# -*- coding: utf-8 -*-
"""真实按一次 Ctrl+Alt+E，验证全局热键能不能唤起桌面词典。"""
import ctypes
import io
import sys
import time
from ctypes import wintypes

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

user32 = ctypes.windll.user32

KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12      # Alt
VK_E = 0x45
INPUT_KEYBOARD = 1
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_byte * 24)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]


def send(vk, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0,
                          time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


log_path = sys.argv[1] if len(sys.argv) > 1 else r"logs\desktop.log"

before = ""
try:
    with open(log_path, "r", encoding="utf-8") as f:
        before = f.read()
except FileNotFoundError:
    pass

print("发送 Ctrl+Alt+E …")
send(VK_CONTROL)
send(VK_MENU)
send(VK_E)
time.sleep(0.05)
send(VK_E, up=True)
send(VK_MENU, up=True)
send(VK_CONTROL, up=True)

time.sleep(1.5)

after = ""
try:
    with open(log_path, "r", encoding="utf-8") as f:
        after = f.read()
except FileNotFoundError:
    pass

new_lines = [ln for ln in after.splitlines() if ln not in before.splitlines()]
if new_lines:
    print("热键触发后新增的日志：")
    for ln in new_lines[-4:]:
        print("   ", ln)
    hit = any("显示窗口" in ln for ln in new_lines)
    print("\n结论:", "✅ 全局热键可用" if hit else "⚠️ 有日志但不是显示窗口，需人工确认")
else:
    print("❌ 没有任何新日志 —— 热键没触发（可能被其它软件占用）")

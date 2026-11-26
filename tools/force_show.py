# -*- coding: utf-8 -*-
"""把已有窗口强制显示出来，验证窗口是否只是被隐藏而非渲染失败。"""
import ctypes
import io
import sys
import time
from ctypes import wintypes

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

SW_SHOW = 5
SW_SHOWNORMAL = 1
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040

hwnd = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if not hwnd:
    print("用法: python tools/diag_window.py <hwnd>")
    sys.exit(1)

print("显示前 IsWindowVisible =", bool(user32.IsWindowVisible(hwnd)))
user32.ShowWindow(hwnd, SW_SHOW)
user32.ShowWindow(hwnd, SW_SHOWNORMAL)
user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
time.sleep(0.8)
print("显示后 IsWindowVisible =", bool(user32.IsWindowVisible(hwnd)))

rect = wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
print(f"窗口位置 = ({rect.left},{rect.top}) - ({rect.right},{rect.bottom})")
print("置顶 =", bool(user32.GetWindowLongW(hwnd, -20) & 0x00000008))

# 看看窗口有没有被绘制：取样几个点观察是否全黑/全透明做不到，
# 但可以查它是不是分层窗口（layered）以及透明度 alpha
exstyle = user32.GetWindowLongW(hwnd, -20)
print("WS_EX_LAYERED =", bool(exstyle & 0x00080000))

# -*- coding: utf-8 -*-
"""诊断：桌面词典进程/窗口到底在不在、在哪、是否可见。"""
import ctypes
import io
import sys
from ctypes import wintypes

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

rows = []


def cb(hwnd, lparam):
    length = user32.GetWindowTextLengthW(hwnd)
    if length:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if "EdgeEnglish" in title or "桌面词典" in title:
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            rows.append({
                "hwnd": hwnd,
                "title": title,
                "pid": pid.value,
                "rect": (rect.left, rect.top, rect.right, rect.bottom),
                "visible": bool(user32.IsWindowVisible(hwnd)),
                "iconic": bool(user32.IsIconic(hwnd)),
                "topmost": bool(user32.GetWindowLongW(hwnd, -20) & 0x00000008),
            })
    return True


user32.EnumWindows(EnumWindowsProc(cb), 0)

print("=== 屏幕 ===")
print("  主屏:", user32.GetSystemMetrics(0), "x", user32.GetSystemMetrics(1), "（物理像素）")

print("=== 找到的窗口 ===")
if not rows:
    print("  ❌ 没有任何标题含 EdgeEnglish / 桌面词典 的窗口")
else:
    for r in rows:
        l, t, rr, b = r["rect"]
        w, h = rr - l, b - t
        onscreen = not (rr <= 0 or b <= 0 or l >= user32.GetSystemMetrics(0) or t >= user32.GetSystemMetrics(1))
        print(f"  hwnd={r['hwnd']}  pid={r['pid']}  「{r['title']}」")
        print(f"     位置=({l},{t}) 尺寸={w}x{h}  可见={r['visible']}  最小化={r['iconic']}  置顶={r['topmost']}  在屏幕内={onscreen}")

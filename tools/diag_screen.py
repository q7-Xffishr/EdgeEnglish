# -*- coding: utf-8 -*-
"""
抓屏分析：桌面词典那个区域到底画出了什么。

判定逻辑：
  窗口正常渲染 → 区域内会出现大片近白色（半透明面板）+ 深色文字像素 + 蓝色强调
  窗口没画出来 → 区域里只有背景（壁纸/其它窗口），没有白色面板
"""
import ctypes
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server", "vendor"))

from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication(sys.argv)

args = [a for a in sys.argv[1:] if not a.startswith("-")]
rect = None
if len(args) >= 4:
    rect = tuple(int(a) for a in args[:4])

for screen in QGuiApplication.screens():
    geo = screen.geometry()
    print(f"屏幕 {screen.name()}: 逻辑坐标 {geo.width()}x{geo.height()} @({geo.x()},{geo.y()})  DPR={screen.devicePixelRatio()}")

screen = QGuiApplication.primaryScreen()
shot = screen.grabWindow(0)          # 整屏
img = shot.toImage()
print(f"抓屏尺寸: {img.width()}x{img.height()}")

if rect:
    l, t, r, b = rect
    # 传入的是物理像素，抓屏也是物理像素
    l = max(0, min(l, img.width() - 2))
    t = max(0, min(t, img.height() - 2))
    r = max(l + 1, min(r, img.width() - 1))
    b = max(t + 1, min(b, img.height() - 1))
    crop = img.copy(l, t, r - l, b - t)
    print(f"分析区域: ({l},{t})-({r},{b})  {crop.width()}x{crop.height()}")

    total = 0
    near_white = 0
    dark = 0
    blue = 0
    for y in range(0, crop.height(), 4):
        for x in range(0, crop.width(), 4):
            c = crop.pixelColor(x, y)
            total += 1
            rr, gg, bb = c.red(), c.green(), c.blue()
            if rr > 225 and gg > 225 and bb > 225:
                near_white += 1
            elif rr < 110 and gg < 110 and bb < 110:
                dark += 1
            if abs(rr - 0x25) < 40 and abs(gg - 0x63) < 40 and abs(bb - 0xeb) < 40:
                blue += 1

    pct = lambda n: 100.0 * n / max(1, total)
    print(f"  采样点 {total}")
    print(f"  近白像素 {pct(near_white):.1f}%   （面板底 → 应该 >25%）")
    print(f"  深色像素 {pct(dark):.2f}%    （文字 → 应该 >0.3%）")
    print(f"  蓝色像素 {pct(blue):.2f}%    （按钮 → 应该 >0）")

    ok = pct(near_white) > 20 and pct(dark) > 0.15
    print("\n结论:", "✅ 窗口已正常绘制" if ok else "❌ 窗口区域看不到面板/文字（没画出来或被遮挡）")
    crop.save(os.path.join(ROOT, "logs", "diag-crop.png"), "PNG")
    print("已保存抓图片段: logs/diag-crop.png")
else:
    print("用法: python tools/diag_screen.py <left> <top> <right> <bottom>")

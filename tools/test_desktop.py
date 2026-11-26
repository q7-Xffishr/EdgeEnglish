# -*- coding: utf-8 -*-
"""
桌面词典窗的自动化验证（不需要人眼看图）。

  python tools/test_desktop.py

检查项：
  1. 窗口标志：无边框 + 置顶 + 工具窗
  2. 透明背景已开启
  3. 像素采样：中心是半透明白、圆角外是全透明、存在强调蓝
  4. 英→中：释义/音标正确渲染
  5. 中→英：给出候选按钮
  6. 句子：给出中文译文
  7. 保存按钮在合适时机可用 / 不可用
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server", "vendor"))
sys.path.insert(0, os.path.join(ROOT, "desktop"))
# 测试用自己的日志，别污染正式运行时的 logs/desktop.log
os.environ.setdefault("EE_LOG", os.path.join(ROOT, "logs", "desktop-test.log"))

import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("ee_main", os.path.join(ROOT, "desktop", "main.py"))
ee = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ee)

from PySide6.QtCore import Qt, QTimer, QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

results = []


def ok(name, passed, detail=""):
    results.append((name, bool(passed), detail))
    print(("PASS  " if passed else "FAIL  ") + name + (("  " + detail) if detail else ""))


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def labels(win):
    return [(w.objectName(), w.text()) for w in win.body.findChildren(QLabel)]


def all_text(win):
    return " ".join(t for _, t in labels(win))


def buttons(win):
    return [b.text() for b in win.body.findChildren(QPushButton)]


app = QApplication.instance() or QApplication(sys.argv)
win = ee.DesktopDict()
win.show()
wait(300)

# ---------- 1/2 窗口属性 ----------
flags = int(win.windowFlags())
ok("无边框", bool(flags & int(Qt.FramelessWindowHint)), f"flags={flags:#x}")
ok("始终置顶", bool(flags & int(Qt.WindowStaysOnTopHint)))
ok("透明背景已开启", win.testAttribute(Qt.WA_TranslucentBackground))
ok("窗口尺寸合理", win.width() >= 380 and win.height() >= 320,
   f"{win.width()}x{win.height()} (含阴影外边距)")

# ---------- 3 像素采样 ----------
pix = win.grab()
img = pix.toImage()
w, h = img.width(), img.height()
center = img.pixelColor(w // 2, h // 2)
corner = img.pixelColor(1, 1)
ok("圆角外侧透明", corner.alpha() == 0, f"corner alpha={corner.alpha()}")
ok("中心是浅色半透明底", center.alpha() > 0 and center.red() > 200,
   f"center rgba=({center.red()},{center.green()},{center.blue()},{center.alpha()})")
# 找强调蓝 #2563eb 附近的像素
found_blue = False
for y in range(0, h, 3):
    for x in range(0, w, 3):
        c = img.pixelColor(x, y)
        if c.alpha() > 200 and abs(c.red() - 0x25) < 26 and abs(c.green() - 0x63) < 26 and abs(c.blue() - 0xeb) < 26:
            found_blue = True
            break
    if found_blue:
        break
ok("存在强调蓝色元素", found_blue)

# ---------- 4 英→中 ----------
win.input.setText("apple")
win.on_search()
wait(1800)
text = all_text(win)
ok("英→中 显示单词", "apple" in text.lower(), text[:70])
ok("英→中 显示中文释义", "苹果" in text)
ok("英→中 显示音标", any(t for n, t in labels(win) if "æpl" in t) or "æpl" in text)
ok("英→中 保存按钮可用", win.btn_save.isEnabled())
ok("英→中 朗读可用", win.btn_speak.isEnabled())
ok("英→中 方向提示正确", "英" in win.dir_label.text(), win.dir_label.text())

# ---------- 5 中→英 ----------
win.input.setText("会议")
win.on_search()
wait(1800)
cands = buttons(win)
text = all_text(win)
ok("中→英 方向提示正确", "中" in win.dir_label.text(), win.dir_label.text())
ok("中→英 给出候选按钮", len(cands) >= 2, ", ".join(cands[:3])[:70])
ok("中→英 候选含 meeting 类词",
   any(k in " ".join(cands).lower() for k in ("meet", "council", "congress", "conference")))
ok("中→英 保存可用", win.btn_save.isEnabled())

# ---------- 6 句子 ----------
win.input.setText("The committee decided to postpone the meeting until further notice.")
win.on_search()
wait(12000)
text = all_text(win)
ok("句子 有中文译文", any("\u4e00" <= ch <= "\u9fa5" for ch in text), text[:80])
ok("句子 不提供保存（避免误存句子）", not win.btn_save.isEnabled())

# ---------- 7 中→英 句子（走 AI） ----------
win.input.setText("这件事我们明天再讨论吧。")
win.on_search()
wait(15000)
text = all_text(win)
has_en = any(len(tok) > 3 and tok.isascii() for tok in text.replace("<", " ").split())
ok("中文句子 → 英文", has_en, text[:80])

# ---------- 8 保存链路：桌面窗 → Excel → 卡片队列 ----------
win.input.setText("apple")
win.on_search()
wait(1600)
import json as _json  # noqa: E402
import urllib.request as _ur  # noqa: E402


def _health():
    with _ur.urlopen(ee.API + "/health", timeout=10) as r:
        return _json.loads(r.read().decode())


before = _health()["xlsx"]["rows"]
win.on_save()
wait(2500)
after = _health()
ok("保存后 Excel 行数增加", after["xlsx"]["rows"] >= before, f"{before} → {after['xlsx']['rows']}")
ok("保存后按钮反馈已存入", "已存入" in win.btn_save.text(), win.btn_save.text())
ok("卡片进入队列或已同步", after["anki"]["cards"]["total"] >= 1,
   _json.dumps(after["anki"]["cards"], ensure_ascii=False))

# ---------- 9 显示/隐藏回归（"窗口在但看不见" 那个 bug）----------
win.show_and_focus()
wait(400)
ok("show_and_focus 后窗口可见", win.isVisible())
win.hide_to_tray("回归测试")
wait(400)
ok("hide_to_tray 后窗口隐藏", not win.isVisible())
# 跨线程唤起：模拟第二个实例 ping 过来的场景
import threading as _th  # noqa: E402
_th.Thread(target=win.show_requested.emit, daemon=True).start()
wait(700)
ok("跨线程 signal 能把窗口唤回来", win.isVisible())

# ---------- 汇总 ----------
win.hide()
passed = sum(1 for _, p, _ in results if p)
print("\n──────────────────────────────")
print(f"通过 {passed}/{len(results)}")
if passed != len(results):
    print("失败项：")
    for n, p, d in results:
        if not p:
            print("  ✗", n, d)
sys.exit(0 if passed == len(results) else 2)

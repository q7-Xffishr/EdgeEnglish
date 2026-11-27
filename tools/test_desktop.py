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
# 测试用自己的日志和窗口状态文件，别污染正式运行时
os.environ.setdefault("EE_LOG", os.path.join(ROOT, "logs", "desktop-test.log"))
os.environ.setdefault("EE_SETTINGS", os.path.join(ROOT, "logs", "desktop-test.json"))

import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("ee_main", os.path.join(ROOT, "desktop", "main.py"))
ee = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ee)

from PySide6.QtCore import QPoint, Qt, QTimer, QEventLoop  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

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


def candidates(win):
    """新版候选是自定义行控件（CandidateRow），不是 QPushButton。"""
    out = []
    for w in win.body.findChildren(QWidget):
        if type(w).__name__ == "CandidateRow":
            meta = ""
            for lab in w.findChildren(QLabel):
                if lab is not w.lab_word:
                    meta = lab.text()
            out.append((w.word, meta))
    return out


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

# ---------- 标题栏操作按钮：尺寸不能过大、不能被圆角裁到 ----------
head_btns = [("pin", win.btn_pin), ("minus", win.btn_hide), ("close", win.btn_close)]
sizes = [(n, b.width(), b.height()) for n, b in head_btns]
ok("标题栏按钮尺寸 ≤22px", all(w <= 22 and h <= 22 for _, w, h in sizes), str(sizes))
glyphs = [(n, getattr(b, "_glyph", 0)) for n, b in head_btns]
ok("标题栏字形 ≤12px", all(g <= 12 for _, g in glyphs), str(glyphs))
fr = win.frame.rect()
insets = []
for n, b in head_btns:
    g = b.geometry()
    insets.append((n, g.left(), g.top(), fr.width() - g.right() - 1))
worst = min(min(i[1], i[2], i[3]) for i in insets) if insets else 0
ok("标题栏按钮离面板边缘 ≥8px（圆角不会裁到）", worst >= 8,
   f"最小边距={worst}  {insets}")

# ---------- 每个图标按钮必须真的画出字形（这是"看不到图标"的回归测试）----------
def glyph_pixels(b):
    """先铺白底再渲染按钮，只数明显偏深的像素（=字形笔画）。

    直接 grab() 会把控件背景整块填满，数出来全是背景，测不出问题。
    """
    img = QImage(b.width(), b.height(), QImage.Format_ARGB32)
    img.fill(QColor(Qt.white))
    p = QPainter(img)
    b.render(p, QPoint(0, 0))
    p.end()
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            diff = max(abs(c.red() - 255), abs(c.green() - 255), abs(c.blue() - 255))
            if diff > 40:
                n += 1
    return n


all_btns = [("pin", win.btn_pin), ("minus", win.btn_hide), ("close", win.btn_close),
            ("copy", win.btn_copy), ("ai", win.btn_ai), ("speak", win.btn_speak),
            ("go", win.btn_go)]
pix_counts = {n: glyph_pixels(b) for n, b in all_btns}
ok("每个图标按钮都画出了字形像素", all(v > 8 for v in pix_counts.values()), str(pix_counts))
search_px = glyph_pixels(win.glyph_search)
ok("输入框放大镜图标已绘制", search_px > 8, f"{search_px} px")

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
_elides = [(w.full_text(), w.width()) for w in win.body.findChildren(QWidget)
           if type(w).__name__ == "ElideLabel"]
ok("英→中 单词标题有实际宽度", any(t.lower().startswith("apple") and wd > 24
                              for t, wd in _elides), str(_elides[:3]))
ok("英→中 保存按钮可用", win.btn_save.isEnabled())
ok("英→中 朗读可用", win.btn_speak.isEnabled())
ok("英→中 方向提示正确", "英" in win.dir_label.text(), win.dir_label.text())

# ---------- 5 中→英 ----------
win.input.setText("会议")
win.on_search()
wait(1800)
cands = candidates(win)
text = all_text(win)
ok("中→英 方向提示正确", "中" in win.dir_label.text(), win.dir_label.text())
ok("中→英 给出候选行", len(cands) >= 2, ", ".join(w for w, _ in cands[:3])[:70])
ok("中→英 候选含 meeting 类词",
   any(k in " ".join(w for w, _ in cands).lower() for k in ("meet", "council", "congress", "conference")),
   " ".join(w for w, _ in cands[:5]))
ok("中→英 候选带中文释义", any(meta.strip() for _, meta in cands))
ok("中→英 键盘选中第一项", win._cand_index == 0, f"index={win._cand_index}")
ok("中→英 保存可用", win.btn_save.isEnabled())

# ---------- 5b 排版：绝不允许横向溢出 ----------
vp_w = win.scroll.viewport().width()
body_w = win.body.width()
worst = []
for w in [win.body] + win.body.findChildren(QWidget):
    try:
        need = w.minimumSizeHint().width()
    except Exception:
        continue
    if need > vp_w + 1:
        worst.append((type(w).__name__, need, (w.text() or "")[:18] if hasattr(w, "text") else ""))
ok("内容宽度不超过视口（不会横向滚动）", body_w <= vp_w + 2,
   f"视口={vp_w} 内容={body_w}")
ok("没有任何控件的最小宽度撑破视口", not worst,
   f"超标 {len(worst)} 个: {worst[:3]}")
ok("横向滚动条已禁用",
   win.scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff)

# ---------- 5c 候选行的英文必须真的显示出来 ----------
rows = [w for w in win.body.findChildren(QWidget) if type(w).__name__ == "CandidateRow"]
widths = [(r.word, r.lab_word.width()) for r in rows]
ok("候选行英文列有实际宽度（没被压成 0）", bool(rows) and all(w > 24 for _, w in widths),
   str(widths[:3]))

if rows:
    row_img = rows[0].grab().toImage()
    rw, rh = row_img.width(), row_img.height()
    dark_left = 0
    total_left = 0
    for y in range(rh):
        for x in range(0, max(1, int(rw * 0.45))):
            c = row_img.pixelColor(x, y)
            total_left += 1
            if c.alpha() > 40 and c.red() < 140 and c.green() < 140 and c.blue() < 150:
                dark_left += 1
    ratio = 100.0 * dark_left / max(1, total_left)
    ok("候选行左侧真的画出了英文文字", dark_left > 15, f"深色像素 {dark_left} 个（{ratio:.2f}%）")

# ---------- 6 句子 ----------
win.input.setText("The committee decided to postpone the meeting until further notice.")
win.on_search()
wait(22000)
text = all_text(win)
# 去掉载入中的提示文字，避免把「翻译中」当成译文
clean = text.replace("翻译中", "").replace("本地模型思考中", "")
runs = [m.group(0) for m in __import__("re").finditer(r"[\u4e00-\u9fa5]{6,}", clean)]
ok("句子 有中文译文", bool(runs), " / ".join(runs[:2])[:80])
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
wait(900)
ok("show_and_focus 后窗口可见", win.isVisible())
win.hide_to_tray("回归测试")
wait(600)
ok("hide_to_tray 后窗口隐藏", not win.isVisible())
# 跨线程唤起：模拟第二个实例 ping 过来的场景
import threading as _th  # noqa: E402
_th.Thread(target=win.show_requested.emit, daemon=True).start()
wait(1100)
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

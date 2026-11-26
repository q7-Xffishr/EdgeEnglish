# -*- coding: utf-8 -*-
"""translate.py 自测"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "server"))

import translate as T  # noqa: E402

print("=== 方向判断 ===")
for s in [
    "apple",
    "postpone the meeting",
    "会议",
    "延期",
    "今天天气不错，我们去公园散步吧。",
    "I would rather stay home.",
    "解决问题",
    "会议记录",
]:
    d = T.detect(s)
    print("  {:34} -> {}/{}".format(s[:32], d["direction"], d["kind"]))

print()
print("=== 中→英候选 ===")
for term in ["非凡", "苹果", "会议", "延期", "仔细", "解决问题", "图书馆", "预订"]:
    cands = T.cn_candidates(term, 5)
    line = ", ".join("{}({})".format(c["word"], c["rank"]) for c in cands) or "(无)"
    print("  {:8} -> {}".format(term, line))

print()
print("=== 候选补全信息 ===")
cands = T.cn_candidates("延期", 3)
info = T.enrich([c["word"] for c in cands])
for w, v in info.items():
    print("  {} {} {}".format(w, v["phonetic"], v["translation"][:2]))

# -*- coding: utf-8 -*-
"""
中英双向翻译的核心逻辑（不含 AI 调用，AI 由 server.py 注入）。

  * 英 → 中：走 ECDICT 词库（和插件完全同一份数据）
  * 中 → 英：
      - 单词级：走 cn_index.db 反查（94k 中文词条 → 英文候选，按常用度排序）
      - 句子级：交给 Ollama
  * 自动判断方向：含中文 → 中译英；不含中文 → 英译中

    from translate import detect, cn_candidates, enrich
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DICT_DB = os.path.join(BASE_DIR, "data", "ecdict.db")
CN_DB = os.path.join(BASE_DIR, "data", "cn_index.db")

_lock = threading.Lock()
_conns: dict[str, sqlite3.Connection] = {}

CJK_RE = re.compile(r"[\u4e00-\u9fa5]")
EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*")
TRAIL_PARTICLES = ("的", "地", "得", "了", "着", "们", "子", "儿")
PUNCT_RE = re.compile(r"[\s\u3000,，。.!！?？;；:：、\"'“”‘’()（）\[\]【】]+")


def _conn(which: str) -> sqlite3.Connection | None:
    path = DICT_DB if which == "dict" else CN_DB
    if not os.path.exists(path):
        return None
    with _lock:
        c = _conns.get(which)
        if c is None:
            c = sqlite3.connect(f"file:{path.replace(os.sep, '/')}?mode=ro", uri=True,
                                check_same_thread=False)
            c.row_factory = sqlite3.Row
            _conns[which] = c
        return c


def cn_index_ready() -> bool:
    return os.path.exists(CN_DB)


def reset() -> None:
    with _lock:
        for c in _conns.values():
            try:
                c.close()
            except Exception:
                pass
        _conns.clear()


# --------------------------------------------------------------------------
# 方向与粒度判断
# --------------------------------------------------------------------------
def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def detect(text: str) -> dict:
    """判断翻译方向和粒度。"""
    t = (text or "").strip()
    cjk_count = len(CJK_RE.findall(t))
    en_words = EN_WORD_RE.findall(t)
    en_count = len(en_words)

    if cjk_count:
        direction = "cn2en"
        # 中文句子的判断：长了，或带句末标点，或中文词数较多
        is_sentence = (
            len(t) > 12
            or bool(re.search(r"[。！？；，、]", t))
            or (cjk_count > 6)
        )
        kind = "sentence" if is_sentence else "word"
        # 一个中文词条其实可以是 2-6 个字，太短就不当句子
        if kind == "sentence" and len(t) <= 8 and not re.search(r"[。！？；]", t):
            kind = "word"
    else:
        direction = "en2zh"
        is_sentence = en_count >= 3 or len(t) > 24 or bool(re.search(r"[.!?;]", t))
        kind = "sentence" if is_sentence else "word"

    return {
        "direction": direction,
        "kind": kind,
        "query": t,
        "cjk_count": cjk_count,
        "en_word_count": en_count,
    }


# --------------------------------------------------------------------------
# 中文 → 英文候选
# --------------------------------------------------------------------------
def _variants(term: str) -> list[str]:
    """一个中文查询词的若干写法，提高命中率。"""
    out = [term]
    for p in TRAIL_PARTICLES:
        if term.endswith(p) and len(term) > len(p) + 1:
            out.append(term[: -len(p)])
    if not term.endswith("的"):
        out.append(term + "的")
    return out


def cn_candidates(term: str, limit: int = 8) -> list[dict]:
    """中文词 → 英文候选（带常用度排名，越小越常用）。"""
    con = _conn("cn")
    if con is None:
        return []
    term = PUNCT_RE.sub("", (term or "").strip())
    if not term:
        return []

    found: dict[str, int] = {}

    def add(rows):
        for r in rows:
            w = r["word"]
            rk = r["rank"] if r["rank"] is not None else 900000
            if w not in found or rk < found[w]:
                found[w] = rk

    with _lock:
        for v in _variants(term):
            add(con.execute(
                "SELECT word, rank FROM cn WHERE cn = ? ORDER BY rank LIMIT ?", (v, limit * 2)
            ).fetchall())
        if len(found) < limit:
            add(con.execute(
                "SELECT word, rank FROM cn WHERE cn LIKE ? ORDER BY rank LIMIT ?",
                (f"%{term}%", limit * 3),
            ).fetchall())
        # 中文是前缀（如查「图书」想找「图书馆」）
        if len(found) < limit and len(term) >= 2:
            add(con.execute(
                "SELECT word, rank FROM cn WHERE cn LIKE ? ORDER BY rank LIMIT ?",
                (f"{term}%", limit * 3),
            ).fetchall())

    ordered = sorted(found.items(), key=lambda kv: (kv[1], kv[0]))[:limit]
    return [{"word": w, "rank": r} for w, r in ordered]


# --------------------------------------------------------------------------
# 给英文词补上音标和中文释义（候选列表展示用）
# --------------------------------------------------------------------------
def enrich(words: list[str]) -> dict[str, dict]:
    con = _conn("dict")
    if con is None or not words:
        return {}
    out: dict[str, dict] = {}
    lohi = [(w, w.lower()) for w in words]
    with _lock:
        for w, low in lohi:
            row = con.execute(
                "SELECT word, phonetic, translation, definition, exchange "
                "FROM dict WHERE word_lower = ? LIMIT 1", (low,)
            ).fetchone()
            if row is None:
                continue
            tr = []
            for line in re.split(r"\\n|\n", row["translation"] or ""):
                line = line.strip()
                if line:
                    tr.append(line)
            out[w] = {
                "word": row["word"],
                "phonetic": (row["phonetic"] or "").strip(),
                "translation": tr[:4],
                "definition": [d.strip() for d in re.split(r"\\n|\n", row["definition"] or "") if d.strip()][:2],
            }
    return out

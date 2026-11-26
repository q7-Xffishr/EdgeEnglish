# -*- coding: utf-8 -*-
"""
构建「中文 → 英文」反查索引。

ECDICT 是英汉词典（英文词 → 中文释义）。要支持「输入中文查英文」，
就得把释义里的中文拆出来做一张倒排索引：

    translation: "a. 非凡的, 特别的, 非常的; n. 特派"   (extraordinary)
                 ↓ 拆词
    cn_index: (非凡的, extraordinary, 频率排名) ...

生成 server/data/cn_index.db，含两张表：
  cn(cn_term, word, rank)   —— 中文词 → 英文候选，rank 越小越常用
  meta(key, value)          —— 构建信息

    python tools/build_cn_index.py
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DICT_DB = os.path.join(ROOT, "server", "data", "ecdict.db")
OUT_DB = os.path.join(ROOT, "server", "data", "cn_index.db")

# 每个中文词最多保留几个英文候选（按常用度排序）
MAX_CANDIDATES = 8
# 只索引常用度排名在这个数字以内的词（0 = 不限；用 bnc/frq 判断）
MAX_RANK = 200000

# 需要从释义里剥掉的噪音
POS_RE = re.compile(r"(?<![A-Za-z])(?:[a-z]{1,5}\.\s*&?\s*)+", re.I)   # n. / vt. / a. & ad.
BRACKET_RE = re.compile(r"[（(\[【]([^）)\]】]*)[）)\]】]")
SPLIT_RE = re.compile(r"[,，;；/、|\n\r\t]+")
CJK_RE = re.compile(r"[\u4e00-\u9fa5]+")

# 括号里如果是这类语法标注，整段丢掉；否则保留里面的中文（"书(籍)" → "书籍"）
GRAMMAR_NOTE_RE = re.compile(
    r"复数|单数|过去式|过去分词|现在分词|进行时|比较级|最高级|第三人称|"
    r"缩写|略|口语|书面|俚语|方言|古|罕|通常|常|尤|多|作|参见|同|亦|＝|=|即"
)

# 单独出现没有检索价值的字词（只去掉真正没信息量的）
STOP_TERMS = {
    "的", "了", "地", "得", "着", "是", "和", "与", "或", "等", "被", "把", "让",
    "某物", "某人", "表示", "用于", "指", "即", "而", "则",
}


def fix_brackets(s: str) -> str:
    """括号处理：语法标注整段去掉，其余保留内容。"""
    def repl(m):
        inner = (m.group(1) or "").strip()
        if not inner:
            return " "
        if GRAMMAR_NOTE_RE.search(inner):
            return " "
        # 纯中文且很短 → 当作词的一部分保留
        if len(inner) <= 3 and CJK_RE.fullmatch(inner.replace("的", "")):
            return inner
        return " "
    return BRACKET_RE.sub(repl, s)


def clean_terms(translation: str) -> list[str]:
    """从一条中文释义里拆出可用作检索的中文词。"""
    if not translation:
        return []
    s = POS_RE.sub(" ", translation)
    s = fix_brackets(s)
    terms = []
    for chunk in SPLIT_RE.split(s):
        chunk = chunk.strip()
        if not chunk:
            continue
        # 去掉英文残留、空格
        chunk = re.sub(r"[A-Za-z0-9.\-'_]+", "", chunk).strip()
        if not chunk:
            continue
        # 太长的多半是整句解释，不要
        if len(chunk) > 14:
            continue
        # 只保留纯中文片段
        for piece in CJK_RE.findall(chunk):
            piece = piece.strip()
            if len(piece) < 2:      # 单字噪音太大
                continue
            if piece in STOP_TERMS:
                continue
            terms.append(piece)
    # 去重保序
    seen = set()
    out = []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def rank_of(bnc, frq) -> int:
    """常用度排名，越小越常用；没有就当作很靠后。"""
    vals = [v for v in (bnc, frq) if isinstance(v, int) and v > 0]
    return min(vals) if vals else 900000


def main() -> int:
    if not os.path.exists(DICT_DB):
        print(f"[错误] 找不到词库 {DICT_DB}")
        print("先运行: node tools/download_ecdict.mjs && python tools/build_dict.py")
        return 1

    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)
    tmp = OUT_DB + ".building"
    for p in (tmp, tmp + "-journal", tmp + "-wal", tmp + "-shm"):
        if os.path.exists(p):
            os.remove(p)

    print(f"[1/4] 建库 {tmp}")
    out = sqlite3.connect(tmp)
    out.executescript(
        """
        CREATE TABLE cn (cn TEXT, word TEXT, rank INTEGER);
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
        """
    )
    out.execute("PRAGMA journal_mode=OFF")
    out.execute("PRAGMA synchronous=OFF")
    out.execute("PRAGMA cache_size=-150000")

    print(f"[2/4] 读取 {DICT_DB} 并拆词…")
    t0 = time.time()
    src = sqlite3.connect(f"file:{DICT_DB.replace(os.sep, '/')}?mode=ro", uri=True)
    cur = src.execute("SELECT word, translation, bnc, frq FROM dict")
    bucket: dict[str, list[tuple[int, str]]] = {}
    n_word = 0
    for word, translation, bnc, frq in cur:
        n_word += 1
        r = rank_of(bnc, frq)
        if MAX_RANK and r > MAX_RANK:
            continue
        for term in clean_terms(translation or ""):
            bucket.setdefault(term, []).append((r, word))
        if n_word % 200000 == 0:
            print(f"      … 已处理 {n_word:,} 个词，累计 {len(bucket):,} 个中文词条")
    src.close()
    print(f"      共 {n_word:,} 个英文词 → {len(bucket):,} 个中文词条")

    print("[3/4] 每词条只留最常用的前 %d 个英文候选…" % MAX_CANDIDATES)
    rows = []
    for term, cands in bucket.items():
        cands.sort(key=lambda x: (x[0], x[1]))
        seen = set()
        picked = []
        for r, w in cands:
            lw = w.lower()
            if lw in seen:
                continue
            seen.add(lw)
            picked.append((term, w, r))
            if len(picked) >= MAX_CANDIDATES:
                break
        rows.extend(picked)
        if len(rows) >= 100000:
            out.executemany("INSERT INTO cn VALUES (?,?,?)", rows)
            rows = []
    if rows:
        out.executemany("INSERT INTO cn VALUES (?,?,?)", rows)

    print("[4/4] 建索引并打包…")
    out.execute("CREATE INDEX idx_cn ON cn(cn)")
    out.execute(
        "INSERT INTO meta VALUES ('built_at', ?), ('source', ?), ('entries', ?)",
        (time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(DICT_DB),
         str(out.execute("SELECT COUNT(*) FROM cn").fetchone()[0])),
    )
    out.commit()
    out.execute("VACUUM")
    out.commit()
    total = out.execute("SELECT COUNT(*) FROM cn").fetchone()[0]
    out.close()

    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    os.replace(tmp, OUT_DB)

    size = os.path.getsize(OUT_DB) / 1048576
    print(f"\n完成：{OUT_DB}")
    print(f"  中文词条 : {len(bucket):,}")
    print(f"  索引行数 : {total:,}")
    print(f"  体积     : {size:.1f} MB")
    print(f"  耗时     : {time.time() - t0:.1f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())

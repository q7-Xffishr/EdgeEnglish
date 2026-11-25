# -*- coding: utf-8 -*-
"""
把 ECDICT 的 ecdict.csv 转成本地 SQLite 词库。

    python tools/build_dict.py

生成 server/data/ecdict.db，含两张表：
  dict (word, word_lower, phonetic, translation, definition, pos, tag, bnc, frq, exchange, collins, oxford)
  forms(form_lower, base)   ← 变形索引，went→go、running→run、apples→apple
"""
from __future__ import annotations

import csv
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "data", "ecdict.csv")
DB_PATH = os.path.join(ROOT, "server", "data", "ecdict.db")

SCHEMA = """
CREATE TABLE dict (
    word        TEXT PRIMARY KEY,
    word_lower  TEXT,
    phonetic    TEXT,
    translation TEXT,
    definition  TEXT,
    pos         TEXT,
    tag         TEXT,
    bnc         INTEGER,
    frq         INTEGER,
    exchange    TEXT,
    collins     INTEGER,
    oxford      INTEGER
);
CREATE TABLE forms (
    form_lower TEXT,
    base       TEXT
);
"""

# exchange 里表示"这是某种变形"的键 → 该变形应当反向映射回原词
FORM_KEYS = ("p", "d", "i", "3", "r", "t", "s")


def to_int(v):
    try:
        return int(str(v).strip())
    except Exception:
        return None


def main() -> int:
    if not os.path.exists(CSV_PATH):
        print(f"[错误] 找不到词典源文件：{CSV_PATH}")
        print("请先运行: node tools/download_ecdict.mjs")
        return 1

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    tmp = DB_PATH + ".building"
    for p in (tmp, tmp + "-journal", tmp + "-wal", tmp + "-shm"):
        if os.path.exists(p):
            os.remove(p)

    print(f"[1/3] 建库 {tmp}")
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA cache_size=-200000")

    print(f"[2/3] 读取 {CSV_PATH} ...")
    t0 = time.time()
    dict_rows, form_rows = [], []
    n_line = n_ok = 0
    with open(CSV_PATH, "r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            print("[错误] 文件为空")
            return 1
        header = [h.strip().lower() for h in header]
        idx = {name: i for i, name in enumerate(header)}

        def get(row, key, default=""):
            i = idx.get(key)
            if i is None or i >= len(row):
                return default
            return row[i]

        for row in reader:
            n_line += 1
            if not row:
                continue
            word = get(row, "word").strip()
            if not word:
                continue
            exchange = get(row, "exchange").strip()
            dict_rows.append((
                word, word.lower(), get(row, "phonetic").strip() or None,
                get(row, "translation").strip() or None,
                get(row, "definition").strip() or None,
                get(row, "pos").strip() or None, get(row, "tag").strip() or None,
                to_int(get(row, "bnc")), to_int(get(row, "frq")),
                exchange or None,
                to_int(get(row, "collins")), to_int(get(row, "oxford")),
            ))
            n_ok += 1

            if exchange:
                # 形如 p:went/d:gone/i:going/3:goes
                for chunk in exchange.split("/"):
                    if ":" not in chunk:
                        continue
                    k, _, v = chunk.partition(":")
                    k, v = k.strip(), v.strip()
                    if k in FORM_KEYS and v:
                        for part in v.split(","):
                            part = part.strip().lower()
                            if part and part != word.lower():
                                form_rows.append((part, word))

            if len(dict_rows) >= 20000:
                con.executemany("INSERT OR REPLACE INTO dict VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", dict_rows)
                con.executemany("INSERT INTO forms VALUES (?,?)", form_rows)
                dict_rows, form_rows = [], []
                if n_line % 400000 < 20000:
                    print(f"      ... 已处理 {n_line:,} 行")

    if dict_rows:
        con.executemany("INSERT OR REPLACE INTO dict VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", dict_rows)
    if form_rows:
        con.executemany("INSERT INTO forms VALUES (?,?)", form_rows)

    print(f"[3/3] 建索引（{n_ok:,} 词）...")
    con.execute("CREATE INDEX idx_dict_lower ON dict(word_lower)")
    con.execute("CREATE INDEX idx_forms_lower ON forms(form_lower)")
    con.commit()
    con.execute("VACUUM")
    con.commit()

    total = con.execute("SELECT COUNT(*) FROM dict").fetchone()[0]
    forms = con.execute("SELECT COUNT(*) FROM forms").fetchone()[0]
    con.close()

    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    os.replace(tmp, DB_PATH)

    size = os.path.getsize(DB_PATH) / 1048576
    print(f"\n完成：{DB_PATH}")
    print(f"  收录单词 : {total:,}")
    print(f"  变形索引 : {forms:,}")
    print(f"  体积     : {size:.1f} MB")
    print(f"  耗时     : {time.time() - t0:.1f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())

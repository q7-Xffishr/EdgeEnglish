# -*- coding: utf-8 -*-
"""
EdgeEnglish 本地服务  ——  Edge 划词词典插件的后台
====================================================

提供四个能力，全部跑在你自己的电脑上，不联网：

  1. 离线查词     : 查 ECDICT 完整词库 (SQLite)，毫秒级返回音标 / 释义 / 词变形
  2. AI 解释      : 调用本机 Ollama 模型，解释英文句子或词库查不到的生词
  3. 生词保存     : 往 Excel 表格追加一行（去重 + 重复次数累加）
  4. Anki 卡片    : 为每个生词生成发音 wav + 卡片，通过 AnkiConnect 推进 Anki 牌组

只监听 127.0.0.1，局域网其它机器访问不到。

    python server.py                正常启动
    python server.py --port 8766
"""
from __future__ import annotations

import json
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
ANKI_DIR = os.path.join(ROOT_DIR, "anki")

CONFIG_DEFAULT = {
    # 8766：把 8765 让给 AnkiConnect（它默认固定用 8765）
    "port": 8766,
    "ollama": "http://127.0.0.1:11434",
    "model": "qwen2.5:7b",
    "keep_alive": "30m",
    "num_ctx": 3072,
    "timeout": 180,
    "dict_db": os.path.join(BASE_DIR, "data", "ecdict.db"),
    "xlsx": os.path.join(ROOT_DIR, "词汇本.xlsx"),
    "log": os.path.join(ROOT_DIR, "logs", "server.log"),
    "anki": {
        "enabled": True,
        "url": "http://127.0.0.1:8765",
        "api_key": None,
        "deck": "EdgeEnglish",
        "model": "EdgeEnglish 单词",
        "voice": "Microsoft Zira Desktop",
        "rate": 0,
        "copy_to_anki_media": True,
    },
}

CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config() -> dict:
    cfg = json.loads(json.dumps(CONFIG_DEFAULT))  # 深拷贝，避免改到默认值
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user = json.load(f)
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)     # 嵌套配置合并，不会因为少写一项就丢掉默认值
                else:
                    cfg[k] = v
        except Exception as e:  # 配置坏了不影响启动
            print(f"[warn] 读取 config.json 失败，用默认配置: {e}")
    return cfg


CFG = load_config()
XLSX_LOCK = threading.Lock()
LOG_LOCK = threading.Lock()

# 本目录下的模块（server 目录已在 sys.path[0]，直接导入即可）
import anki_cards  # noqa: E402
import translate as tr  # noqa: E402
import tts  # noqa: E402


def log(msg: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(CFG["log"]), exist_ok=True)
        with LOG_LOCK:
            with open(CFG["log"], "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


# --------------------------------------------------------------------------
# 一、离线词典
# --------------------------------------------------------------------------
_DB: sqlite3.Connection | None = None
_DB_LOCK = threading.Lock()
_DB_SIGNATURE: tuple | None = None


def get_db() -> sqlite3.Connection | None:
    """按需建立/刷新数据库连接（词库文件被替换后会自动重连）。"""
    global _DB, _DB_SIGNATURE
    path = CFG["dict_db"]
    if not os.path.exists(path):
        return None
    try:
        sig = (path, os.path.getmtime(path))
    except OSError:
        return None
    with _DB_LOCK:
        if _DB is not None and _DB_SIGNATURE == sig:
            return _DB
        if _DB is not None:
            try:
                _DB.close()
            except Exception:
                pass
        _DB = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        _DB.row_factory = sqlite3.Row
        _DB_SIGNATURE = sig
        return _DB


def db_count() -> int:
    db = get_db()
    if db is None:
        return 0
    try:
        return db.execute("SELECT COUNT(*) FROM dict").fetchone()[0]
    except Exception:
        return 0


CLEAN_RE = re.compile(r"^[^A-Za-z\u00C0-\u024F'’\-]+|[^A-Za-z\u00C0-\u024F'’\-]+$")
WORD_RE = re.compile(r"^[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’\- ]*$")


def clean_word(raw: str) -> str:
    w = (raw or "").strip()
    w = w.replace("’", "'").replace("—", "-").replace("–", "-")
    w = CLEAN_RE.sub("", w)
    w = re.sub(r"['\-]+$", "", w)
    return w


def row_to_dict(row: sqlite3.Row) -> dict:
    def lines(s: str | None) -> list[str]:
        if not s:
            return []
        out = []
        for part in re.split(r"\\n|\r\n|\n", s):
            part = part.strip()
            if part:
                out.append(part)
        return out

    exchange = {}
    ex_raw = row["exchange"] or ""
    # ECDICT exchange 格式: p:过去式/d:过去分词/i:现在分词/3:三单/r:比较级/t:最高级/s:复数/0:原形/1:原形变换
    label = {
        "p": "过去式", "d": "过去分词", "i": "现在分词/进行时",
        "3": "第三人称单数", "r": "比较级", "t": "最高级",
        "s": "复数", "0": "原形", "1": "变换",
    }
    for chunk in ex_raw.split("/"):
        if ":" in chunk:
            k, v = chunk.split(":", 1)
            k, v = k.strip(), v.strip()
            if v:
                exchange[label.get(k, k)] = v

    return {
        "word": row["word"],
        "phonetic": (row["phonetic"] or "").strip(),
        "translation": lines(row["translation"]),
        "definition": lines(row["definition"])[:6],
        "pos": (row["pos"] or "").strip(),
        "tags": [t for t in (row["tag"] or "").split() if t],
        "collins": row["collins"],
        "oxford": row["oxford"],
        "bnc": row["bnc"],
        "frq": row["frq"],
        "exchange": exchange,
    }


def lookup_word(raw: str) -> dict:
    """返回 {'found': bool, 'entry': {...} | None, 'via': 'exact'|'lemma'|'None'}"""
    word = clean_word(raw)
    if not word or len(word) > 64:
        return {"found": False, "entry": None, "query": word}
    db = get_db()
    if db is None:
        return {"found": False, "entry": None, "query": word}

    low = word.lower()
    try:
        cur = db.execute(
            "SELECT * FROM dict WHERE word_lower = ? LIMIT 1", (low,)
        )
        row = cur.fetchone()
        if row is None:
            # 也许是复数/时态变形 → 查变形表找原形
            cur = db.execute(
                "SELECT base FROM forms WHERE form_lower = ? LIMIT 3", (low,)
            )
            bases = [r["base"] for r in cur.fetchall()]
            for b in bases:
                cur = db.execute(
                    "SELECT * FROM dict WHERE word_lower = ? LIMIT 1", (b.lower(),)
                )
                row = cur.fetchone()
                if row is not None:
                    entry = row_to_dict(row)
                    entry["matched_form"] = word
                    return {"found": True, "entry": entry, "query": word, "via": "lemma"}
        if row is not None:
            return {"found": True, "entry": row_to_dict(row), "query": word, "via": "exact"}
    except sqlite3.Error as e:
        log(f"[dict] 查询出错: {e}")
    return {"found": False, "entry": None, "query": word}


# --------------------------------------------------------------------------
# 二、Ollama 调用
# --------------------------------------------------------------------------
def ollama_post(path: str, payload: dict, timeout: int | None = None) -> dict:
    url = CFG["ollama"].rstrip("/") + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout or CFG["timeout"]) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ollama_get(path: str, timeout: int = 10) -> dict:
    url = CFG["ollama"].rstrip("/") + path
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ollama_models() -> list[str]:
    try:
        return [m["name"] for m in ollama_get("/api/tags").get("models", [])]
    except Exception as e:
        log(f"[ollama] 无法获取模型列表: {e}")
        return []


def pick_model() -> str:
    """配置里写的模型没有时，按英语学习优先级自动挑一个可用的。"""
    models = ollama_models()
    if not models:
        return CFG["model"]
    if CFG["model"] in models:
        return CFG["model"]
    for want in ("qwen2.5:7b", "qwen2.5", "llama3.1:8b", "qwen2.5-coder:7b"):
        for m in models:
            if m == want or m.startswith(want.split(":")[0]):
                log(f"[ollama] 配置模型 {CFG['model']} 不存在，改用 {m}")
                return m
    return models[0]


SENTENCE_SCHEMA_HINT = """严格输出一个 JSON 对象，不要输出任何其它文字，字段如下：
{
  "translation": "整句自然、地道、符合中文表达习惯的翻译（不要生硬直译）",
  "grammar": "先说主干（主语+谓语+宾语），再说从句/非谓语/修饰成分各起什么作用，用中文讲清难点；100 字以内",
  "keywords": [{"word": "原文中较难的单词或短语", "meaning": "在此语境下的中文意思"}],
  "usage": "这句话的语气、使用场景，以及 1 个更口语/更正式的说法；80 字以内"
}
keywords 给 2 到 5 个；若句子很短，keywords 可为空数组。"""

WORD_SCHEMA_HINT = """严格输出一个 JSON 对象，不要输出任何其它文字，字段如下：
{
  "phonetic": "国际音标，如 /ˈæpl/，不确定就留空字符串",
  "meanings": [{"pos": "n.", "meaning": "中文释义"}],
  "example": "一个简短英文例句",
  "example_cn": "例句的中文翻译",
  "memory": "记忆技巧或词根词缀提示，40 字以内",
  "context_cn": "把【它所在的句子】逐句翻译成简体中文（必须是中文，绝对不要照抄英文原句）；题目没给这句就返回空字符串"
}
meanings 覆盖该词在上下文里的常见词性，最多 4 条。"""

SYS_TEACHER = (
    "你是一位资深、耐心、表达简洁的中文英语老师，面向中国学生解释英文。"
    "你的回答必须准确、口语化、不啰嗦，不要重复题目原文。"
)


def ai_explain_sentence(sentence: str, context: str = "") -> dict:
    model = pick_model()
    prompt = f"请解释下面这段英文（可能是句子或小段落）。\n\n【英文】\n{sentence}\n"
    if context and context.strip() and context.strip() != sentence.strip():
        prompt += f"\n【上下文】\n{context[:800]}\n"
    prompt += "\n" + SENTENCE_SCHEMA_HINT
    t0 = time.time()
    res = ollama_post(
        "/api/generate",
        {
            "model": model,
            "system": SYS_TEACHER,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "keep_alive": CFG["keep_alive"],
            "options": {"temperature": 0.2, "num_ctx": CFG["num_ctx"], "num_predict": 700},
        },
    )
    raw = (res.get("response") or "").strip()
    data = _parse_json(raw)
    if data is None:
        return {"ok": True, "model": model, "raw": raw, "kind": "sentence",
                "ms": int((time.time() - t0) * 1000)}
    return {
        "ok": True, "model": model, "kind": "sentence",
        "translation": str(data.get("translation", "")).strip(),
        "grammar": str(data.get("grammar", "")).strip(),
        "keywords": [k for k in (data.get("keywords") or []) if isinstance(k, dict)][:6],
        "usage": str(data.get("usage", "")).strip(),
        "ms": int((time.time() - t0) * 1000),
    }


def ai_explain_word(word: str, context: str = "") -> dict:
    model = pick_model()
    prompt = f"请解释下面的英文单词。\n\n【单词】{word}\n"
    if context:
        prompt += (
            f"\n【它所在的句子，用于判断语境】\n{context[:500]}\n"
            f"\n注意：请把上面这句英文翻译成中文，填进 context_cn 字段（不要照抄英文）。\n"
        )
    prompt += "\n" + WORD_SCHEMA_HINT
    t0 = time.time()
    res = ollama_post(
        "/api/generate",
        {
            "model": model,
            "system": SYS_TEACHER,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "keep_alive": CFG["keep_alive"],
            "options": {"temperature": 0.2, "num_ctx": CFG["num_ctx"], "num_predict": 600},
        },
    )
    raw = (res.get("response") or "").strip()
    data = _parse_json(raw)
    if data is None:
        return {"ok": True, "model": model, "raw": raw, "kind": "word",
                "ms": int((time.time() - t0) * 1000)}
    meanings = [m for m in (data.get("meanings") or []) if isinstance(m, dict)][:5]
    return {
        "ok": True, "model": model, "kind": "word",
        "phonetic": str(data.get("phonetic", "")).strip(),
        "meanings": meanings,
        "example": str(data.get("example", "")).strip(),
        "example_cn": str(data.get("example_cn", "")).strip(),
        "memory": str(data.get("memory", "")).strip(),
        "context_cn": str(data.get("context_cn", "")).strip(),
        "ms": int((time.time() - t0) * 1000),
    }


CN2EN_SCHEMA_HINT = """严格输出一个 JSON 对象，不要输出任何其它文字，字段如下：
{
  "translation": "最地道最常用的英文译文（单词级只给那一个单词的原形；句子级给完整英文句子）",
  "alternatives": ["备选说法1", "备选说法2"],
  "note": "用词或搭配提示，40 字以内（比如该用哪个介词、口语还是书面）"
}
alternatives 给 0 到 3 个，不要凑数。"""


def ai_translate_cn2en(text: str, kind: str = "sentence", context: str = "") -> dict:
    """中文 → 英文（走本地模型）。"""
    model = pick_model()
    if kind == "word":
        ask = (
            f"请把下面的中文词翻译成最恰当的英文单词。\n\n【中文】{text}\n\n"
            "要求：优先给最常用、最地道的那个单词的原形（动词用原形、名词用单数）；"
            "如果中文是动宾短语（如“解决问题”），给对应的动词（solve）而不是名词。\n"
        )
    else:
        ask = (
            f"请把下面的中文翻译成自然地道的英文。\n\n【中文】{text}\n\n"
            "要求：不要逐字直译；保持原文语气；专有名词按英文习惯处理。\n"
        )
    if context:
        ask += f"\n【上下文】{context[:400]}\n"
    ask += "\n" + CN2EN_SCHEMA_HINT

    t0 = time.time()
    res = ollama_post(
        "/api/generate",
        {
            "model": model,
            "system": SYS_TEACHER,
            "prompt": ask,
            "stream": False,
            "format": "json",
            "keep_alive": CFG["keep_alive"],
            "options": {"temperature": 0.3, "num_ctx": CFG["num_ctx"], "num_predict": 500},
        },
    )
    raw = (res.get("response") or "").strip()
    data = _parse_json(raw) or {}
    alts = [str(a).strip() for a in (data.get("alternatives") or []) if str(a).strip()][:3]
    return {
        "ok": True, "model": model, "kind": kind,
        "translation": str(data.get("translation", "")).strip(),
        "alternatives": alts,
        "note": str(data.get("note", "")).strip(),
        "raw": "" if data else raw,
        "ms": int((time.time() - t0) * 1000),
    }


def do_translate(text: str, want_ai: bool = False) -> dict:
    """中英双向翻译的统一入口（桌面小窗和插件都能用）。"""
    t0 = time.time()
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return {"ok": False, "error": "内容是空的"}
    if len(text) > 800:
        text = text[:800]

    d = tr.detect(text)
    out = {
        "ok": True,
        "query": text,
        "direction": d["direction"],
        "kind": d["kind"],
    }

    # ---------------- 英 → 中 ----------------
    if d["direction"] == "en2zh":
        if d["kind"] == "word":
            found = lookup_word(text)
            if found.get("found"):
                out["entry"] = found["entry"]
                out["source"] = "dict"
            else:
                try:
                    out["ai"] = ai_explain_word(found.get("query") or text, "")
                    out["source"] = "ai"
                except Exception as e:
                    out["ok"] = False
                    out["error"] = f"词库没收录，AI 也调用失败：{e}"
        else:
            try:
                out["ai"] = ai_explain_sentence(text, "")
                out["source"] = "ai"
                out["translation"] = out["ai"].get("translation", "")
            except Exception as e:
                out["ok"] = False
                out["error"] = f"AI 翻译失败：{e}"
        out["ms"] = int((time.time() - t0) * 1000)
        return out

    # ---------------- 中 → 英 ----------------
    cands = []
    if d["kind"] == "word":
        cands = tr.cn_candidates(text, limit=8)
        if cands:
            info = tr.enrich([c["word"] for c in cands])
            for c in cands:
                c.update(info.get(c["word"], {}))

    out["candidates"] = cands
    out["cn_index_ready"] = tr.cn_index_ready()

    # 词级且有词库候选 → 直接给，不打扰模型（秒回）
    need_ai = want_ai or d["kind"] == "sentence" or not cands
    if need_ai:
        try:
            out["ai"] = ai_translate_cn2en(text, d["kind"])
            out["source"] = "ai" if not cands else "dict+ai"
        except Exception as e:
            out["source"] = "dict"
            out["ai_error"] = str(e)
    else:
        out["source"] = "dict"

    out["ms"] = int((time.time() - t0) * 1000)
    return out


def _parse_json(text: str) -> dict | None:
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


# --------------------------------------------------------------------------
# 三、Excel 生词本
# --------------------------------------------------------------------------
HEADERS = ["序号", "单词", "音标", "中文释义", "上下文句子", "保存时间", "重复次数", "Anki"]
WIDTHS = [6, 20, 18, 46, 52, 20, 10, 14]
WRAP_COLS = (3, 4)        # 中文释义 / 上下文句子 自动换行
BOLD_COLS = (1,)          # 单词加粗
CENTER_COLS = (0, 6, 7)   # 序号 / 重复次数 / Anki 居中

# 旧版列名 → 新版列名（用于把老表格自动迁到新格式）
LEGACY_MAP = {
    "序号": 0, "单词": 1, "音标": 2, "中文释义": 3, "上下文句子": 4,
    "来源网站": None, "页面标题": None, "保存时间": 5, "重复次数": 6, "Anki": 7,
}


def _xlsx_read_rows() -> list[list]:
    """读出生词本的数据行（不含表头），并按当前 8 列格式归一化。

    兼容旧版 9 列（带「来源网站」「页面标题」）的表格：
    读到旧表头会自动按列名重排，丢掉那两列，数据不丢。
    """
    from xlsx_lite import read_rows

    path = CFG["xlsx"]
    if not os.path.exists(path):
        return []
    try:
        rows = read_rows(path)
    except Exception as e:
        log(f"[xlsx] 读取失败，将重建: {e}")
        return []

    header = [str(c).strip() for c in rows[0]] if rows else []
    if header and header[0] == HEADERS[0]:
        rows = rows[1:]
        if header != HEADERS:
            # 旧格式 → 按列名映射到新顺序
            idx = {}
            for i, name in enumerate(header):
                if name in HEADERS:
                    idx[name] = i
            rebuilt = []
            for r in rows:
                new = []
                for name in HEADERS:
                    i = idx.get(name)
                    new.append(str(r[i]) if i is not None and i < len(r) else "")
                rebuilt.append(new)
            log(f"[xlsx] 检测到旧版表头 {header}，已自动迁移为 {HEADERS}")
            rows = rebuilt

    fixed = []
    for r in rows:
        r = list(r) + [""] * (len(HEADERS) - len(r))
        fixed.append(r[: len(HEADERS)])
    out = [r for r in fixed if any(str(c).strip() for c in r)]
    # 序号列补全
    for i, r in enumerate(out, start=1):
        if not str(r[0]).strip():
            r[0] = i
    return out


def _xlsx_write_rows(rows: list[list]) -> None:
    from xlsx_lite import write_rows

    path = CFG["xlsx"]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".writing"
    write_rows(
        tmp, rows,
        headers=HEADERS, widths=WIDTHS,
        wrap_cols=WRAP_COLS, bold_cols=BOLD_COLS, center_cols=CENTER_COLS,
    )
    try:
        os.replace(tmp, path)
    except PermissionError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def save_word(payload: dict) -> dict:
    """保存单词：写 Excel + 落卡片数据 + 丢进后台队列做发音/AI/推 Anki。

    这个函数本身只做本地磁盘操作，几百毫秒就返回；耗时的部分全在后台线程。
    """
    word = clean_word(str(payload.get("word", "")))
    if not word:
        return {"ok": False, "error": "单词为空"}

    # 用本地词库补齐最完整的词条信息（比插件传过来的更全）
    entry: dict = {}
    try:
        found = lookup_word(word)
        if found.get("found"):
            entry = found.get("entry") or {}
    except Exception as e:
        log(f"[save] 查词库失败（不影响保存）: {e}")

    phonetic = str(payload.get("phonetic") or entry.get("phonetic") or "").strip()
    meaning = str(payload.get("meaning") or "").strip()
    if not meaning and entry.get("translation"):
        meaning = "；".join(entry["translation"])
    context = re.sub(r"\s+", " ", str(payload.get("context", "") or "")).strip()[:400]

    seq = 1
    is_new = True
    total = 0
    saved_ok = False
    err_msg = ""

    with XLSX_LOCK:
        last_err = None
        for _ in range(3):
            try:
                rows = _xlsx_read_rows()
                now = datetime.now().strftime("%Y-%m-%d %H:%M")
                hit = None
                for i, r in enumerate(rows):
                    if str(r[1]).strip().lower() == word.lower():
                        hit = i
                        break
                if hit is not None:
                    r = rows[hit]
                    try:
                        cnt = int(float(r[6] or 1)) + 1
                    except (TypeError, ValueError):
                        cnt = 2
                    r[6] = cnt
                    r[5] = now
                    if meaning and not str(r[3]).strip():
                        r[3] = meaning
                    if context and not str(r[4]).strip():
                        r[4] = context
                    r[7] = "待同步"
                    is_new = False
                    seq = r[0]
                else:
                    seq = len(rows) + 1
                    rows.append([seq, word, phonetic, meaning, context, now, 1, "待同步"])
                    is_new = True
                _xlsx_write_rows(rows)
                total = len(rows)
                saved_ok = True
                break
            except PermissionError as e:
                last_err = e
                time.sleep(0.5)
            except Exception as e:
                log(f"[xlsx] 保存失败: {e}")
                err_msg = f"写入 Excel 失败：{e}"
                break
        if not saved_ok and not err_msg:
            err_msg = "Excel 文件正被占用（可能开在 Excel 里），请关闭后重试。"
            log(f"[xlsx] {err_msg} {last_err}")

    if not saved_ok:
        return {"ok": False, "error": err_msg}

    # 落一份卡片数据（词典信息先到位，AI 稍后补），保证 Anki 没开也不丢
    try:
        anki_cards.upsert_card(
            anki_cards_path(), word,
            phonetic=phonetic,
            translation=entry.get("translation") or ([meaning] if meaning else []),
            definition=entry.get("definition") or [],
            exchange=entry.get("exchange") or {},
            example=context,
            example_cn=payload.get("context_cn") or "",
        )
    except Exception as e:
        log(f"[card] 写入 cards.jsonl 失败: {e}")

    enqueue_card(word)

    return {
        "ok": True,
        "file": CFG["xlsx"],
        "row": int(seq) if str(seq).isdigit() else total,
        "is_new": is_new,
        "total": total,
        "anki": "pending",
    }


def set_excel_anki_status(word: str, status: str) -> None:
    """把 Excel 里某个词的 Anki 列改成指定状态。"""
    with XLSX_LOCK:
        try:
            rows = _xlsx_read_rows()
            changed = False
            for r in rows:
                if str(r[1]).strip().lower() == word.lower():
                    if str(r[7]) != status:
                        r[7] = status
                        changed = True
                    break
            if changed:
                _xlsx_write_rows(rows)
        except Exception as e:
            log(f"[xlsx] 更新 Anki 状态失败: {e}")


# --------------------------------------------------------------------------
# 四、Anki 卡片后台流水线
# --------------------------------------------------------------------------
CARD_QUEUE: queue.Queue[str] = queue.Queue()
_QA_LOCK = threading.Lock()
_worker_started = False
_syncer: "anki_cards.AnkiSyncer | None" = None
_syncer_lock = threading.Lock()
_last_sync_error = ""
_running_word = ""


def anki_cfg() -> dict:
    return CFG.get("anki") or {}


def anki_cards_path() -> str:
    return os.path.join(ANKI_DIR, "cards.jsonl")


def anki_media_dir() -> str:
    return os.path.join(ANKI_DIR, "media")


def anki_export_path() -> str:
    return os.path.join(ANKI_DIR, "导入到Anki.txt")


def anki_sync_log() -> str:
    return os.path.join(ANKI_DIR, "sync.log")


def sync_log(msg: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    log("[anki] " + msg)
    try:
        os.makedirs(ANKI_DIR, exist_ok=True)
        with open(anki_sync_log(), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def get_syncer() -> "anki_cards.AnkiSyncer":
    global _syncer
    with _syncer_lock:
        if _syncer is None:
            _syncer = anki_cards.AnkiSyncer(anki_cfg())
        return _syncer


def reset_syncer() -> None:
    global _syncer
    with _syncer_lock:
        _syncer = None


def anki_online() -> bool:
    if not anki_cfg().get("enabled", True):
        return False
    try:
        return get_syncer().client.ping()
    except Exception:
        return False


def find_anki_media_dir() -> str | None:
    """定位 Anki 的 collection.media 目录，用于把发音文件放进去。"""
    appdata = os.environ.get("APPDATA") or ""
    base = os.path.join(appdata, "Anki2")
    if not base or not os.path.isdir(base):
        return None
    best = None
    for name in os.listdir(base):
        media = os.path.join(base, name, "collection.media")
        if os.path.isdir(media):
            try:
                mtime = os.path.getmtime(media)
            except OSError:
                mtime = 0
            if best is None or mtime > best[0]:
                best = (mtime, media)
    return best[1] if best else None


def copy_audio_to_anki(filename: str) -> bool:
    """把 wav 复制进 Anki 媒体库（不装 AnkiConnect 直接导入时也能发音）。"""
    if not filename or not anki_cfg().get("copy_to_anki_media", True):
        return False
    src = os.path.join(anki_media_dir(), filename)
    if not os.path.exists(src):
        return False
    dst_dir = find_anki_media_dir()
    if not dst_dir:
        return False
    dst = os.path.join(dst_dir, filename)
    try:
        if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
            return True
        with open(src, "rb") as fi, open(dst, "wb") as fo:
            fo.write(fi.read())
        return True
    except Exception as e:
        log(f"[anki] 复制发音到 Anki 媒体库失败: {e}")
        return False


def export_anki_tsv() -> int:
    try:
        cards = anki_cards.load_cards(anki_cards_path())
        n = anki_cards.export_tsv(anki_export_path(), cards)
        return n
    except Exception as e:
        log(f"[anki] 导出导入文件失败: {e}")
        return 0


def process_card(word: str, do_ai: bool = True) -> dict:
    """完整流水线：发音 → AI 详解 → 推 Anki → 回写 Excel 状态。"""
    global _last_sync_error, _running_word
    _running_word = word
    result = {"word": word, "audio": None, "ai": False, "synced": False, "error": ""}
    try:
        card = anki_cards.get_card(anki_cards_path(), word) or anki_cards.empty_card(word)

        # 1) 发音
        if not card.get("audio"):
            name = tts.ensure_audio(
                word, anki_media_dir(),
                voice=anki_cfg().get("voice", ""),
                rate=int(anki_cfg().get("rate", 0) or 0),
            )
            if name:
                card = anki_cards.upsert_card(anki_cards_path(), word, audio=name)
        result["audio"] = card.get("audio")

        # 2) AI 详解（失败不影响后续）
        if do_ai and not card.get("ai"):
            try:
                ctx = card.get("example") or ""
                ai = ai_explain_word(word, ctx)
                if ai.get("ok"):
                    card = anki_cards.upsert_card(anki_cards_path(), word, ai={
                        "phonetic": ai.get("phonetic", ""),
                        "meanings": ai.get("meanings", []),
                        "example": ai.get("example", ""),
                        "example_cn": ai.get("example_cn", ""),
                        "memory": ai.get("memory", ""),
                    })
                    # 顺手把「你遇到的那句话」的翻译补上，卡片例句才有中文
                    ctx_cn = str(ai.get("context_cn") or "").strip()
                    if ctx and ctx_cn and not card.get("example_cn"):
                        # 模型有时会照抄英文，做一道中文校验
                        if re.search(r"[\u4e00-\u9fa5]", ctx_cn) and ctx_cn.lower() != ctx.strip().lower():
                            card = anki_cards.upsert_card(
                                anki_cards_path(), word, example_cn=ctx_cn
                            )
                        else:
                            sync_log(f"{word}  模型返回的例句译文不是中文，已丢弃")
                    result["ai"] = True
            except Exception as e:
                sync_log(f"{word}  AI 生成失败（先用词典内容做卡）: {e}")

        # 3) 发音复制进 Anki 媒体库（不装插件手动导入时也能发音，和 Anki 是否开着无关）
        if card.get("audio"):
            copy_audio_to_anki(card["audio"])

        # 4) 推 Anki
        if not anki_cfg().get("enabled", True):
            result["error"] = "已在配置里关闭 Anki 同步"
            set_excel_anki_status(word, "已关闭")
            return result
        try:
            syncer = get_syncer()
            if not syncer.client.ping():
                raise anki_cards.AnkiOffline("Anki 没开，或 AnkiConnect 没装")
            pushed = syncer.push(card, anki_media_dir())
            anki_cards.update_anki_state(
                anki_cards_path(), word,
                synced=True, note_id=pushed["note_id"], error=None,
                synced_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
            result["synced"] = True
            _last_sync_error = ""
            set_excel_anki_status(word, "✓ 已同步")
            sync_log(f"{word}  已{'更新' if pushed['updated'] else '加入'} Anki（noteId={pushed['note_id']}）")
        except Exception as e:
            msg = str(e)
            result["error"] = msg
            _last_sync_error = msg
            reset_syncer()
            anki_cards.update_anki_state(anki_cards_path(), word, synced=False, error=msg)
            set_excel_anki_status(word, "待同步")
            sync_log(f"{word}  推送失败: {msg}")
    except Exception as e:
        log(f"[card] 处理 {word} 出错: {e}")
        result["error"] = str(e)
    finally:
        _running_word = ""
        export_anki_tsv()
    return result


def _card_worker():
    while True:
        word = CARD_QUEUE.get()
        try:
            process_card(word)
        except Exception as e:
            log(f"[card] 队列处理异常: {e}")
        finally:
            CARD_QUEUE.task_done()


def start_card_worker() -> None:
    global _worker_started
    with _QA_LOCK:
        if _worker_started:
            return
        t = threading.Thread(target=_card_worker, name="anki-cards", daemon=True)
        t.start()
        _worker_started = True
        log("[card] 卡片后台线程已启动")


def enqueue_card(word: str) -> None:
    start_card_worker()
    CARD_QUEUE.put(word)


def sync_pending() -> dict:
    """把所有未同步的卡片重新排进队列。"""
    cards = anki_cards.load_cards(anki_cards_path())
    pending = [c["word"] for c in cards.values() if not c.get("anki", {}).get("synced")]
    for w in pending:
        set_excel_anki_status(w, "待同步")
        enqueue_card(w)
    sync_log(f"补同步：排队 {len(pending)} 个单词")
    return {"ok": True, "queued": len(pending), "total": len(cards)}


def anki_status() -> dict:
    cfg = anki_cfg()
    st = anki_cards.stats(anki_cards_path())
    online = anki_online()
    media_dir = find_anki_media_dir()
    return {
        "ok": True,
        "enabled": bool(cfg.get("enabled", True)),
        "online": online,
        "url": cfg.get("url"),
        "deck": cfg.get("deck"),
        "model": cfg.get("model"),
        "voice": cfg.get("voice"),
        "queue": CARD_QUEUE.qsize(),
        "running": _running_word,
        "last_error": _last_sync_error,
        "cards": st,
        "anki_media_dir": media_dir,
        "dir": ANKI_DIR,
        "files": {
            "cards": anki_cards_path(),
            "media": anki_media_dir(),
            "export": anki_export_path(),
            "log": anki_sync_log(),
        },
    }


def xlsx_stats() -> dict:
    path = CFG["xlsx"]
    if not os.path.exists(path):
        return {"exists": False, "path": path, "rows": 0}
    try:
        with XLSX_LOCK:
            n = len(_xlsx_read_rows())
        return {"exists": True, "path": path, "rows": n}
    except Exception as e:
        return {"exists": True, "path": path, "rows": 0, "error": str(e)}


# --------------------------------------------------------------------------
# HTTP 服务
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "EdgeEnglish/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音默认日志
        pass

    # ---------- 工具 ----------
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    # ---------- 路由 ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        path = u.path.rstrip("/") or "/"

        if path in ("/", "/health"):
            models = ollama_models()
            return self._send({
                "ok": True,
                "name": "EdgeEnglish 本地服务",
                "port": CFG["port"],
                "dict_words": db_count(),
                "dict_ready": db_count() > 0,
                "model": pick_model(),
                "configured_model": CFG["model"],
                "ollama_online": bool(models),
                "models": models,
                "xlsx": xlsx_stats(),
                "cn_index_ready": tr.cn_index_ready(),
                "anki": {
                    "enabled": bool(anki_cfg().get("enabled", True)),
                    "online": anki_online(),
                    "deck": anki_cfg().get("deck"),
                    "queue": CARD_QUEUE.qsize(),
                    "cards": anki_cards.stats(anki_cards_path()),
                },
            })

        if path == "/speak":
            """朗读一个英文词（桌面小窗用）：生成 wav 并播放，不写进 anki 目录。"""
            word = clean_word(str((qs.get("w") or [""])[0]))
            if not word:
                return self._send({"ok": False, "error": "单词为空"})
            try:
                cache = os.path.join(ROOT_DIR, "logs", "tts")
                name = tts.ensure_audio(
                    word, cache,
                    voice=anki_cfg().get("voice", ""),
                    rate=int(anki_cfg().get("rate", 0) or 0),
                )
                if not name:
                    return self._send({"ok": False, "error": "生成发音失败"})
                path_wav = os.path.join(cache, name)
                try:
                    import winsound
                    winsound.PlaySound(path_wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
                except Exception as e:
                    return self._send({"ok": False, "error": f"播放失败：{e}"})
                return self._send({"ok": True, "file": path_wav})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/status":
            return self._send(anki_status())

        if path == "/anki/voices":
            try:
                return self._send({"ok": True, "voices": tts.list_voices(),
                                   "selected": tts.pick_english_voice(anki_cfg().get("voice", ""))})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/test":
            cfg = anki_cfg()
            try:
                syncer = get_syncer()
                ver = syncer.client.invoke("version")
                decks = syncer.client.invoke("deckNames") or []
                models = syncer.client.invoke("modelNames") or []
                return self._send({
                    "ok": True,
                    "anki_connect_version": ver,
                    "url": cfg.get("url"),
                    "deck_exists": cfg.get("deck") in decks,
                    "model_exists": cfg.get("model") in models,
                    "decks": decks,
                    "models": models,
                })
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/export":
            n = export_anki_tsv()
            return self._send({"ok": True, "rows": n, "file": anki_export_path()})

        if path == "/anki/cards":
            cards = anki_cards.load_cards(anki_cards_path())
            limit = int((qs.get("limit") or ["20"])[0])
            items = sorted(cards.values(), key=lambda c: c.get("updated", ""), reverse=True)[:limit]
            return self._send({"ok": True, "total": len(cards), "items": items})

        if path == "/open-anki-folder":
            try:
                os.makedirs(ANKI_DIR, exist_ok=True)
                os.startfile(ANKI_DIR)  # noqa: S606
                return self._send({"ok": True, "dir": ANKI_DIR})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/open-anki-export":
            try:
                export_anki_tsv()
                os.startfile(anki_export_path())  # noqa: S606
                return self._send({"ok": True, "file": anki_export_path()})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/word":
            q = (qs.get("q") or [""])[0]
            result = lookup_word(q)
            if not result["found"]:
                ctx = (qs.get("context") or [""])[0]
                try:
                    ai = ai_explain_word(result["query"] or q, ctx)
                    return self._send({"ok": True, "found": False, "word": result["query"],
                                       "source": "ai", "ai": ai})
                except Exception as e:
                    log(f"[word] AI 兜底失败: {e}")
                    return self._send({"ok": False, "found": False, "word": result["query"],
                                       "error": f"词库未收录，且本机模型调用失败：{e}"})
            return self._send({"ok": True, "found": True, "source": "dict",
                               "word": result["query"], "entry": result["entry"],
                               "via": result.get("via")})

        if path == "/open-file":
            p = CFG["xlsx"]
            try:
                if os.path.exists(p):
                    os.startfile(p)  # noqa: S606  Windows only
                    return self._send({"ok": True, "file": p})
                return self._send({"ok": False, "error": "生词本还不存在，保存第一个单词后就有啦。"})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/open-folder":
            try:
                os.startfile(os.path.dirname(CFG["xlsx"]))  # noqa: S606
                return self._send({"ok": True})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        return self._send({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        body = self._body()

        if path == "/explain":
            text = str(body.get("text", "")).strip()
            context = str(body.get("context", "")).strip()
            mode = body.get("mode", "sentence")
            if not text:
                return self._send({"ok": False, "error": "内容为空"})
            try:
                if mode == "word":
                    return self._send(ai_explain_word(text, context))
                return self._send(ai_explain_sentence(text, context))
            except urllib.error.URLError as e:
                log(f"[explain] Ollama 连不上: {e}")
                return self._send({
                    "ok": False,
                    "error": "连不上本机 Ollama，请确认 Ollama 正在运行（任务栏有羊驼图标），或在终端执行 ollama serve。",
                })
            except Exception as e:
                log(f"[explain] 失败: {e}")
                return self._send({"ok": False, "error": str(e)})

        if path == "/translate":
            text = str(body.get("text") or body.get("q") or "").strip()
            want_ai = bool(body.get("ai", False))
            try:
                return self._send(do_translate(text, want_ai))
            except Exception as e:
                log(f"[translate] 失败: {e}")
                return self._send({"ok": False, "error": str(e)})

        if path == "/save":
            try:
                return self._send(save_word(body))
            except Exception as e:
                log(f"[save] 失败: {e}")
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/config":
            """改 Anki 相关配置并写回 config.json"""
            allowed = ("enabled", "deck", "model", "voice", "rate", "copy_to_anki_media", "url")
            cfg = anki_cfg()
            changed = {}
            for k in allowed:
                if k in body:
                    v = body[k]
                    if k == "rate":
                        try:
                            v = int(v)
                        except (TypeError, ValueError):
                            continue
                    if k in ("enabled", "copy_to_anki_media"):
                        v = bool(v)
                    cfg[k] = v
                    changed[k] = v
            if not changed:
                return self._send({"ok": False, "error": "没有可更新的字段"})
            try:
                user_cfg = {}
                if os.path.exists(CONFIG_PATH):
                    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                        user_cfg = json.load(f)
                user_cfg.setdefault("anki", {}).update(changed)
                user_cfg["port"] = CFG["port"]
                with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                    json.dump(user_cfg, f, ensure_ascii=False, indent=2)
                reset_syncer()
                log(f"[anki] 配置已更新: {changed}")
            except Exception as e:
                return self._send({"ok": False, "error": f"保存配置失败：{e}"})
            return self._send({"ok": True, "anki": anki_cfg()})

        if path == "/anki/try-voice":
            try:
                word = clean_word(str(body.get("word") or "hello"))
                name = tts.ensure_audio_batch(
                    [(word, word)], anki_media_dir(),
                    voice=anki_cfg().get("voice", ""),
                    rate=int(anki_cfg().get("rate", 0) or 0),
                    force=True,
                ).get(word)
                if not name:
                    return self._send({"ok": False, "error": "生成发音失败"})
                path_wav = os.path.join(anki_media_dir(), name)
                try:
                    import winsound
                    winsound.PlaySound(path_wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
                except Exception:
                    pass
                return self._send({"ok": True, "file": path_wav})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/sync":
            try:
                return self._send(sync_pending())
            except Exception as e:
                log(f"[anki] 补同步失败: {e}")
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/process":
            """手动重新处理某个词：词库刷新 + AI + 推 Anki"""
            word = clean_word(str(body.get("word", "")))
            if not word:
                return self._send({"ok": False, "error": "单词为空"})
            try:
                return self._send({"ok": True, "result": process_card(word, do_ai=bool(body.get("ai", True)))})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/anki/audio":
            word = clean_word(str(body.get("word", "")))
            if not word:
                return self._send({"ok": False, "error": "单词为空"})
            try:
                name = tts.ensure_audio(
                    word, anki_media_dir(),
                    voice=anki_cfg().get("voice", ""),
                    rate=int(anki_cfg().get("rate", 0) or 0),
                )
                if name:
                    anki_cards.upsert_card(anki_cards_path(), word, audio=name)
                    copy_audio_to_anki(name)
                return self._send({"ok": bool(name), "file": name})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        if path == "/warmup":
            """预热模型：让第一次查词不用等模型加载。"""
            try:
                model = pick_model()
                ollama_post("/api/generate", {
                    "model": model, "prompt": "hi", "stream": False,
                    "keep_alive": CFG["keep_alive"],
                    "options": {"num_predict": 1},
                }, timeout=240)
                return self._send({"ok": True, "model": model})
            except Exception as e:
                return self._send({"ok": False, "error": str(e)})

        return self._send({"ok": False, "error": "not found"}, 404)


def warmup_model_async() -> None:
    """后台把模型加载进内存，这样第一次查句子不用等模型加载（7B 首次要几十秒）。"""

    def run():
        try:
            models = ollama_models()
            if not models:
                return
            model = pick_model()
            log(f"[warmup] 正在把模型 {model} 预加载到内存…")
            ollama_post(
                "/api/generate",
                {
                    "model": model,
                    "prompt": "hello",
                    "stream": False,
                    "keep_alive": CFG["keep_alive"],
                    "options": {"num_predict": 1},
                },
                timeout=600,
            )
            log(f"[warmup] 完成，{model} 已就绪")
        except Exception as e:
            log(f"[warmup] 跳过（{e}）")

    t = threading.Thread(target=run, daemon=True)
    t.start()


def main() -> int:
    port = CFG["port"]
    for i, a in enumerate(sys.argv):
        if a == "--port" and i + 1 < len(sys.argv):
            port = int(sys.argv[i + 1])
    CFG["port"] = port

    os.makedirs(ANKI_DIR, exist_ok=True)
    os.makedirs(anki_media_dir(), exist_ok=True)

    n = db_count()
    models = ollama_models()
    anki_up = anki_online()
    card_stats = anki_cards.stats(anki_cards_path())
    print("=" * 68)
    print("  EdgeEnglish 本地服务  已启动")
    print(f"  地址      : http://127.0.0.1:{port}")
    print(f"  词库      : {n:,} 条" if n else "  词库      : 未就绪（请先运行 tools/build_dict.py）")
    print(f"  Ollama    : {'在线，模型 ' + pick_model() if models else '未连接'}")
    print(f"  生词本    : {CFG['xlsx']}")
    print(f"  Anki      : " + (
        f"已连接 牌组「{anki_cfg().get('deck')}」" if anki_up
        else "未连接（Anki 没开或没装 AnkiConnect，卡片会先存在本地等补同步）"
    ))
    print(f"  卡片目录  : {ANKI_DIR}")
    print(f"  卡片统计  : 共 {card_stats['total']} 张 / 已同步 {card_stats['synced']} / 待同步 {card_stats['pending']}")
    print("  关闭窗口或按 Ctrl+C 停止服务")
    print("=" * 68)

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        print(f"\n[错误] 端口 {port} 被占用：{e}")
        print("可能是服务已经在运行了，直接去 Edge 里用插件就行。")
        return 1
    srv.daemon_threads = True
    start_card_worker()
    warmup_model_async()
    if card_stats["pending"] and anki_up:
        sync_log(f"启动时发现 {card_stats['pending']} 个单词待同步，自动补推")
        for c in anki_cards.load_cards(anki_cards_path()).values():
            if not c.get("anki", {}).get("synced"):
                enqueue_card(c["word"])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

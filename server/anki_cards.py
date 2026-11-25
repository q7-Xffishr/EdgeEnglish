# -*- coding: utf-8 -*-
"""
Anki 对接：卡片数据管理 + AnkiConnect 推送 + 导入文件导出。

设计原则
--------
* cards.jsonl 是唯一真相源：先在本地落盘，再尝试推给 Anki；
  Anki 没开 / 插件没装也不会丢数据，之后可以一键补同步。
* 只新建专属牌组和专属卡片类型，绝不修改用户现有牌组和卡片。
* 所有文本都做 HTML 转义，防止网页内容里的尖括号搞坏卡片。
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

# --------------------------------------------------------------------------
# AnkiConnect 客户端
# --------------------------------------------------------------------------
class AnkiError(RuntimeError):
    pass


class AnkiOffline(AnkiError):
    pass


class AnkiClient:
    def __init__(self, url: str = "http://127.0.0.1:8765", api_key: str | None = None, timeout: int = 20):
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def invoke(self, action: str, **params):
        payload = {"action": action, "version": 6, "params": params}
        if self.api_key:
            payload["key"] = self.api_key
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.URLError as e:
            raise AnkiOffline(f"连不上 Anki：{e.reason}") from e
        except Exception as e:
            raise AnkiOffline(f"连不上 Anki：{e}") from e
        try:
            out = json.loads(raw)
        except json.JSONDecodeError:
            raise AnkiError(f"AnkiConnect 返回了非 JSON 内容：{raw[:120]}")
        if not isinstance(out, dict):
            raise AnkiError(f"AnkiConnect 返回格式异常：{str(out)[:120]}")
        if out.get("error"):
            raise AnkiError(str(out["error"]))
        return out.get("result")

    def ping(self) -> bool:
        try:
            self.invoke("version")
            return True
        except AnkiError:
            return False


# --------------------------------------------------------------------------
# 卡片类型的定义
# --------------------------------------------------------------------------
FIELD_NAMES = ["单词", "音标", "释义", "英文释义", "例句", "例句译文", "词形变化", "AI详解", "音频"]

CARD_CSS = """
.card {
  font-family: -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
  font-size: 17px; line-height: 1.65; color: #1e2430; background: #fbfcfe;
  text-align: left; padding: 14px 18px;
}
.nightMode.card, .night_mode .card { background: #1e222c; color: #e8ecf3; }
.ee-word { font-size: 30px; font-weight: 700; letter-spacing: .3px; color: #14418c; }
.nightMode .ee-word { color: #7fb3ff; }
.ee-phon { color: #6b7688; font-size: 15px; margin-top: 2px; }
.ee-audio { margin-top: 8px; }
.ee-audio .replay-button { vertical-align: middle; }
hr#answer { border: none; border-top: 1px solid rgba(0,0,0,.12); margin: 12px 0; }
.nightMode hr#answer { border-top-color: rgba(255,255,255,.15); }
.ee-mean { font-size: 18px; font-weight: 600; }
.ee-mean .pos { color: #2563eb; font-style: italic; font-weight: 600; margin-right: 6px; }
.nightMode .ee-mean .pos { color: #7fb3ff; }
.ee-en { color: #64708a; font-size: 14px; margin-top: 6px; }
.ee-forms { margin-top: 8px; font-size: 13.5px; }
.ee-forms .chip {
  display: inline-block; background: rgba(37,99,235,.10); color: #2b57a8;
  border-radius: 6px; padding: 1px 7px; margin: 2px 4px 2px 0; white-space: nowrap;
}
.nightMode .ee-forms .chip { background: rgba(127,179,255,.16); color: #cfe0ff; }
.ee-ex {
  margin-top: 12px; padding: 9px 12px; border-left: 3px solid #2563eb;
  background: rgba(37,99,235,.06); border-radius: 0 8px 8px 0; font-size: 16px;
}
.nightMode .ee-ex { background: rgba(127,179,255,.10); border-left-color: #7fb3ff; }
.ee-ex b.hl { color: #d92d20; background: rgba(217,45,32,.10); border-radius: 3px; padding: 0 2px; }
.nightMode .ee-ex b.hl { color: #ff9b8f; background: rgba(255,155,143,.14); }
.ee-excn { margin-top: 6px; color: #5b6472; font-size: 14.5px; }
.ee-ai {
  margin-top: 12px; padding: 9px 12px; border-radius: 8px;
  background: rgba(0,0,0,.035); font-size: 14.5px; color: #40495c;
}
.nightMode .ee-ai { background: rgba(255,255,255,.06); color: #cfd6e2; }
.ee-ai .t { font-size: 12px; font-weight: 700; letter-spacing: .4px; color: #8b95a7; margin-bottom: 3px; }
.ee-tag { margin-top: 10px; font-size: 12px; color: #98a2b3; }
"""

FRONT_TMPL = """<div class="ee-word">{{单词}}</div>
{{#音标}}<div class="ee-phon">{{音标}}</div>{{/音标}}
<div class="ee-audio">{{音频}}</div>
"""

BACK_TMPL = """{{FrontSide}}
<hr id="answer">
<div class="ee-mean">{{释义}}</div>
{{#英文释义}}<div class="ee-en">{{英文释义}}</div>{{/英文释义}}
{{#词形变化}}<div class="ee-forms">{{词形变化}}</div>{{/词形变化}}
{{#例句}}<div class="ee-ex">{{例句}}</div>{{/例句}}
{{#例句译文}}<div class="ee-excn">{{例句译文}}</div>{{/例句译文}}
{{#AI详解}}<div class="ee-ai">{{AI详解}}</div>{{/AI详解}}
"""


# --------------------------------------------------------------------------
# 卡片数据（cards.jsonl）
# --------------------------------------------------------------------------
STORE_LOCK = threading.RLock()


def card_key(word: str) -> str:
    return re.sub(r"\s+", " ", (word or "").strip()).lower()


def empty_card(word: str) -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "word": word,
        "key": card_key(word),
        "phonetic": "",
        "translation": [],
        "definition": [],
        "exchange": {},
        "example": "",
        "example_cn": "",
        "ai": None,
        "audio": None,
        "created": now,
        "updated": now,
        "anki": {"synced": False, "note_id": None, "error": None, "synced_at": None},
    }


def load_cards(path: str) -> dict[str, dict]:
    cards: dict[str, dict] = {}
    if not os.path.exists(path):
        return cards
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except json.JSONDecodeError:
                continue
            k = c.get("key") or card_key(c.get("word", ""))
            if k:
                c["key"] = k
                c.setdefault("anki", {"synced": False, "note_id": None, "error": None, "synced_at": None})
                cards[k] = c
    return cards


def save_cards(path: str, cards: dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".writing"
    with open(tmp, "w", encoding="utf-8") as f:
        for c in cards.values():
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def upsert_card(path: str, word: str, **updates) -> dict:
    """新增或更新一张卡片，返回更新后的完整卡片。"""
    with STORE_LOCK:
        cards = load_cards(path)
        k = card_key(word)
        card = cards.get(k) or empty_card(word)
        for field, value in updates.items():
            if value in (None, "", [], {}):
                continue
            card[field] = value
        card["word"] = card.get("word") or word
        card["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cards[k] = card
        save_cards(path, cards)
        return card


def get_card(path: str, word: str) -> dict | None:
    with STORE_LOCK:
        return load_cards(path).get(card_key(word))


def update_anki_state(path: str, word: str, **state) -> dict | None:
    with STORE_LOCK:
        cards = load_cards(path)
        k = card_key(word)
        card = cards.get(k)
        if not card:
            return None
        card.setdefault("anki", {}).update(state)
        card["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_cards(path, cards)
        return card


def stats(path: str) -> dict:
    with STORE_LOCK:
        cards = load_cards(path)
    total = len(cards)
    synced = sum(1 for c in cards.values() if c.get("anki", {}).get("synced"))
    with_audio = sum(1 for c in cards.values() if c.get("audio"))
    with_ai = sum(1 for c in cards.values() if c.get("ai"))
    return {
        "total": total, "synced": synced, "pending": total - synced,
        "with_audio": with_audio, "with_ai": with_ai,
    }


# --------------------------------------------------------------------------
# 卡片内容渲染
# --------------------------------------------------------------------------
POS_RE = re.compile(r"^([a-z]{1,6}\.\s*(?:&\s*[a-z]{1,6}\.\s*)?)(.+)$", re.I)


def _esc(s: str) -> str:
    return html.escape(str(s or ""), quote=False)


def highlight(example: str, word: str) -> str:
    """把例句里的目标单词加粗标红。"""
    if not example:
        return ""
    safe = _esc(example)
    w = _esc(word).strip()
    if not w:
        return safe
    pattern = re.compile(r"(?<![A-Za-z])(" + re.escape(w) + r")(?![A-Za-z])", re.I)
    out, n = pattern.subn(r'<b class="hl">\1</b>', safe)
    if n == 0:
        # 例句里是变形（went / apples）就把共同前缀也算上
        stem = w[: max(3, len(w) - 2)]
        pattern2 = re.compile(r"(?<![A-Za-z])(" + re.escape(stem) + r"[A-Za-z']*)", re.I)
        out, n = pattern2.subn(r'<b class="hl">\1</b>', safe)
    return out


def render_meanings(translation: list[str], ai: dict | None) -> str:
    lines = [t for t in (translation or []) if t.strip()]
    if not lines and ai:
        for m in ai.get("meanings") or []:
            pos = (m.get("pos") or "").strip()
            mean = (m.get("meaning") or "").strip()
            if mean:
                lines.append(f"{pos} {mean}".strip())
    out = []
    for line in lines[:6]:
        m = POS_RE.match(line)
        if m:
            out.append(f'<div><span class="pos">{_esc(m.group(1).strip())}</span>{_esc(m.group(2).strip())}</div>')
        else:
            out.append(f"<div>{_esc(line)}</div>")
    return "".join(out)


def render_forms(exchange: dict) -> str:
    if not exchange:
        return ""
    chips = []
    for k, v in list(exchange.items())[:6]:
        chips.append(f'<span class="chip">{_esc(k)} {_esc(v)}</span>')
    return "".join(chips)


def render_ai(ai: dict | None) -> str:
    if not ai:
        return ""
    parts = []
    if ai.get("memory"):
        parts.append(f'<div class="t">记忆</div><div>{_esc(ai["memory"])}</div>')
    if ai.get("example"):
        parts.append(f'<div class="t">例句</div><div>{_esc(ai["example"])}</div>')
        if ai.get("example_cn"):
            parts.append(f"<div>{_esc(ai['example_cn'])}</div>")
    return "".join(parts)


def build_fields(card: dict) -> dict[str, str]:
    ai = card.get("ai") or {}
    word = card.get("word", "")
    example = card.get("example") or ""
    example_cn = card.get("example_cn") or ""
    if not example and ai.get("example"):
        example = ai["example"]
        example_cn = example_cn or ai.get("example_cn", "")
    audio = card.get("audio")
    return {
        "单词": _esc(word),
        "音标": _esc(card.get("phonetic") or ai.get("phonetic") or ""),
        "释义": render_meanings(card.get("translation") or [], card.get("ai")),
        "英文释义": "".join(f"<div>{_esc(d)}</div>" for d in (card.get("definition") or [])[:3]),
        "例句": highlight(example, word) if example else "",
        "例句译文": _esc(example_cn),
        "词形变化": render_forms(card.get("exchange") or {}),
        "AI详解": render_ai(card.get("ai")),
        "音频": f"[sound:{audio}]" if audio else "",
    }


# --------------------------------------------------------------------------
# 推送到 Anki
# --------------------------------------------------------------------------
class AnkiSyncer:
    """负责建牌组/卡片类型、传媒体、加卡。带缓存，避免每次都查。"""

    def __init__(self, cfg: dict):
        self.client = AnkiClient(
            cfg.get("url", "http://127.0.0.1:8765"),
            cfg.get("api_key"),
            int(cfg.get("timeout", 20)),
        )
        self.deck = cfg.get("deck", "EdgeEnglish")
        self.model = cfg.get("model", "EdgeEnglish 单词")
        self._ready = False
        self._stored_media: set[str] = set()

    def ensure_ready(self) -> None:
        if self._ready:
            return
        decks = self.client.invoke("deckNames") or []
        if self.deck not in decks:
            self.client.invoke("createDeck", deck=self.deck)
        models = self.client.invoke("modelNames") or []
        if self.model not in models:
            self.client.invoke(
                "createModel",
                modelName=self.model,
                inOrderFields=FIELD_NAMES,
                css=CARD_CSS,
                isCloze=False,
                cardTemplates=[{
                    "Name": "单词→释义",
                    "Front": FRONT_TMPL,
                    "Back": BACK_TMPL,
                }],
            )
        self._ready = True

    def store_media(self, media_dir: str, filename: str) -> None:
        if not filename or filename in self._stored_media:
            return
        path = os.path.join(media_dir, filename)
        if not os.path.exists(path):
            return
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        self.client.invoke("storeMediaFile", filename=filename, data=b64)
        self._stored_media.add(filename)

    def push(self, card: dict, media_dir: str) -> dict:
        """推送一张卡片，返回 {note_id, updated:bool}"""
        self.ensure_ready()
        if card.get("audio"):
            self.store_media(media_dir, card["audio"])
        fields = build_fields(card)
        note_id = card.get("anki", {}).get("note_id")
        tags = ["EdgeEnglish"]
        if card.get("ai"):
            tags.append("AI生成")
        if note_id:
            self.client.invoke("updateNoteFields", note={"id": int(note_id), "fields": fields})
            self.client.invoke("addTags", notes=[int(note_id)], tags=" ".join(tags))
            return {"note_id": int(note_id), "updated": True}
        new_id = self.client.invoke(
            "addNote",
            note={
                "deckName": self.deck,
                "modelName": self.model,
                "fields": fields,
                "tags": tags,
                "options": {"allowDuplicate": True, "duplicateScope": "deck"},
            },
        )
        return {"note_id": int(new_id), "updated": False}


# --------------------------------------------------------------------------
# 导出可导入文件（不装插件也能用）
# --------------------------------------------------------------------------
def export_tsv(path: str, cards: dict[str, dict]) -> int:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    rows = 0
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("#separator:tab\n")
        f.write("#html:true\n")
        f.write("#tags column:10\n")
        f.write("\t".join(FIELD_NAMES) + "\t标签\n")
        for card in cards.values():
            fields = build_fields(card)
            cells = []
            for name in FIELD_NAMES:
                v = (fields.get(name) or "").replace("\t", " ").replace("\n", "<br>")
                cells.append(v)
            tag = "EdgeEnglish" + (" AI生成" if card.get("ai") else "")
            cells.append(tag)
            f.write("\t".join(cells) + "\n")
            rows += 1
    return rows

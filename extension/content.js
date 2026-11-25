/**
 * EdgeEnglish 内容脚本
 * 双击单词 → 词的上方浮出半透明圆角释义框
 * 划选英文句子 → 浮出中文讲解框
 * 全部逻辑跑在 Shadow DOM 里，不吃网站样式，也不会弄乱网页。
 */
(function () {
  'use strict';
  if (window.__EDGE_ENGLISH_LOADED__) return;
  window.__EDGE_ENGLISH_LOADED__ = true;

  /* ===================== 状态 ===================== */
  const state = {
    enabled: false,
    settings: null,
    anchor: null,          // {left, top, right, bottom, width, height}
    card: null,            // {type:'word'|'sentence', data, word}
    busy: false,
    lastRequestId: 0,
    lastWordAt: 0
  };

  const WORD_RE = /^[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’\-]*$/;
  const SKIP_TAGS = new Set(['INPUT', 'TEXTAREA', 'SELECT', 'OPTION']);
  const FONT = `"Segoe UI","Microsoft YaHei","PingFang SC","Hiragino Sans GB",Arial,sans-serif`;

  /* ===================== 样式 ===================== */
  const CSS = `
  * { box-sizing: border-box; }
  .card{
    position: relative;
    width: 392px; max-width: min(94vw, 440px);
    max-height: min(58vh, 430px);
    display: flex; flex-direction: column;
    background: rgba(255,255,255,.86);
    color: #1e2430;
    border: 1px solid rgba(255,255,255,.8);
    border-radius: 16px;
    box-shadow: 0 14px 40px rgba(15,23,42,.22), 0 1px 0 rgba(255,255,255,.95) inset;
    -webkit-backdrop-filter: blur(16px) saturate(1.2);
    backdrop-filter: blur(16px) saturate(1.2);
    font-family: ${FONT};
    font-size: 13.5px; line-height: 1.55;
    overflow: hidden;
    animation: eeIn .15s cubic-bezier(.2,.9,.3,1.2);
  }
  @keyframes eeIn{ from{opacity:0; transform:translateY(4px) scale(.985);} to{opacity:1; transform:none;} }
  @media (prefers-color-scheme: dark){
    .card{
      background: rgba(30,34,44,.86);
      color: #e8ecf3;
      border-color: rgba(255,255,255,.14);
      box-shadow: 0 14px 40px rgba(0,0,0,.5);
    }
    .divider{ background: rgba(255,255,255,.12) !important; }
    .muted{ color: #9aa4b6 !important; }
    .chip{ background: rgba(255,255,255,.1) !important; color:#cfd6e2 !important; }
    .btn{ background: rgba(255,255,255,.1) !important; color:#e8ecf3 !important; border-color: rgba(255,255,255,.16) !important; }
    .btn.primary{ background:#3b82f6 !important; color:#fff !important; border-color:#3b82f6 !important; }
    .sec{ background: rgba(255,255,255,.06) !important; }
  }

  .head{
    display: flex; align-items: baseline; gap: 7px;
    padding: 9px 13px 5px;
  }
  .word{
    font-size: 17.5px; font-weight: 700; letter-spacing: .2px;
    font-family: ${FONT};
    word-break: break-word;
  }
  .phon{
    font-size: 12.5px; color: #6b7688; font-family: ${FONT};
    white-space: nowrap;
  }
  .spk{
    margin-left: auto; display: flex; gap: 2px; align-items: center;
    border: none; background: transparent; cursor: pointer; padding: 2px 4px;
    color: #4a5568; font-size: 15px; border-radius: 8px;
  }
  .spk:hover{ background: rgba(0,0,0,.06); }
  .close{
    position: absolute; right: 8px; top: 8px;
    width: 22px; height: 22px; line-height: 20px; text-align: center;
    border: none; border-radius: 50%; cursor: pointer;
    background: rgba(0,0,0,.06); color: #4a5568; font-size: 14px;
    padding: 0;
  }
  .close:hover{ background: rgba(0,0,0,.14); }

  .body{ padding: 0 13px 8px; overflow-y: auto; overflow-x: hidden; }
  .body::-webkit-scrollbar{ width: 8px; }
  .body::-webkit-scrollbar-thumb{ background: rgba(0,0,0,.18); border-radius: 8px; }
  .body::-webkit-scrollbar-track{ background: transparent; }

  .divider{ height: 1px; background: rgba(0,0,0,.08); margin: 1px 0 6px; }

  .m-line{ display: flex; gap: 6px; align-items: flex-start; padding: 1px 0; }
  .pos{
    flex: 0 0 auto; font-size: 12px; font-style: italic; font-weight: 600;
    color: #2563eb; padding-top: 1px; min-width: 26px;
  }
  .m-txt{ flex: 1 1 auto; word-break: break-word; }
  .en-def{ color: #64708a; font-size: 12.5px; padding: 1px 0 1px 0; }
  .muted{ color: #7b8698; font-size: 12.5px; }

  .chip{
    display: inline-block; margin: 2px 4px 2px 0; padding: 1px 7px;
    background: rgba(37,99,235,.10); color: #2b57a8;
    border-radius: 7px; font-size: 12px; white-space: nowrap;
  }
  .chip.soft{ background: rgba(0,0,0,.06); color: #55606f; }

  .sec{
    margin: 7px 0 2px; padding: 7px 9px; border-radius: 10px;
    background: rgba(0,0,0,.035);
  }
  .sec-t{ font-size: 11.5px; font-weight: 700; letter-spacing: .4px; color: #8b95a7; margin-bottom: 3px; }
  .trans{ font-size: 15.5px; line-height: 1.7; font-weight: 600; }
  .kv{ display: flex; gap: 6px; padding: 1px 0; }
  .kv b{ flex: 0 0 auto; font-weight: 600; color: #2563eb; }

  .footer{
    display: flex; gap: 8px; align-items: center;
    padding: 7px 11px;
    border-top: 1px solid rgba(0,0,0,.07);
    background: rgba(255,255,255,.4);
  }
  .btn{
    display: inline-flex; align-items: center; gap: 5px;
    padding: 5px 11px; border-radius: 9px; cursor: pointer;
    border: 1px solid rgba(0,0,0,.1); background: rgba(255,255,255,.85);
    color: #2b3446; font-size: 13px; font-family: ${FONT};
    transition: transform .08s ease, background .15s ease;
    white-space: nowrap;
  }
  .btn:hover{ background:#fff; }
  .btn:active{ transform: scale(.97); }
  .btn.primary{ background:#2563eb; border-color:#2563eb; color:#fff; }
  .btn.primary:hover{ background:#1d4ed8; }
  .btn:disabled{ opacity:.55; cursor: default; }
  .btn.done{ background:#16a34a; border-color:#16a34a; color:#fff; }
  .spacer{ flex: 1 1 auto; }
  .tag{ font-size: 11.5px; color:#93a0b3; }

  .loading{ display: flex; flex-direction: column; gap: 7px; padding: 6px 0 4px; }
  .sk{ height: 11px; border-radius: 6px; background: linear-gradient(90deg, rgba(0,0,0,.07) 25%, rgba(0,0,0,.13) 37%, rgba(0,0,0,.07) 63%); background-size: 400% 100%; animation: eeSk 1.3s ease infinite; }
  @keyframes eeSk{ 0%{background-position:100% 50%;} 100%{background-position:0 50%;} }
  .loading-t{ font-size: 12.5px; color:#7b8698; display:flex; align-items:center; gap:6px; }
  .dot{ width:6px; height:6px; border-radius:50%; background:#2563eb; animation: eePulse 1s ease infinite; }
  @keyframes eePulse{ 0%,100%{opacity:.25;} 50%{opacity:1;} }

  .err{ color:#b42318; font-size:13px; line-height:1.6; padding: 2px 0 6px; }
  .hint{ color:#7b8698; font-size:12px; margin-top:4px; }
  .toast{
    position: fixed; z-index: 2147483647;
    padding: 8px 14px; border-radius: 10px;
    background: rgba(22,163,74,.95); color:#fff;
    font-family: ${FONT}; font-size: 13px;
    box-shadow: 0 8px 24px rgba(0,0,0,.24);
    animation: eeIn .15s ease-out;
  }
  `;

  /* ===================== 悬浮框（Shadow DOM） ===================== */
  let hostEl = null;
  let rootEl = null;
  let cardEl = null;
  let toastEl = null;

  function ensureHost() {
    if (hostEl && document.documentElement.contains(hostEl)) return;
    hostEl = document.createElement('div');
    hostEl.id = '__edge_english_host__';
    hostEl.style.cssText =
      'all:initial; position:fixed; left:0; top:0; width:0; height:0; z-index:2147483647;';
    const shadow = hostEl.attachShadow({ mode: 'open' });
    const style = document.createElement('style');
    style.textContent = CSS;
    const wrap = document.createElement('div');
    wrap.className = 'wrap';
    wrap.style.cssText = 'position:absolute; left:0; top:0;';
    shadow.appendChild(style);
    shadow.appendChild(wrap);
    rootEl = wrap;
    (document.body || document.documentElement).appendChild(hostEl);
  }

  function clearCard() {
    if (rootEl) rootEl.textContent = '';
    cardEl = null;
    state.card = null;
  }

  function hidePanel() {
    clearCard();
    state.anchor = null;
    state.busy = false;
  }

  function placePanel(rect) {
    ensureHost();
    const card = cardEl;
    if (!card || !rect) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cw = card.offsetWidth || 392;

    let left = rect.left + rect.width / 2 - cw / 2;
    left = Math.max(10, Math.min(left, vw - cw - 10));

    // 需求：释义要出现在单词【上方】。
    // 做法：先看上方有多少空间，就把卡片高度限制在上方空间以内（放不下就在框内滚动），
    // 只有在单词贴着页面顶部、上方实在太小的时候才改到下方。
    const gap = 10;
    const spaceAbove = rect.top - gap - 6;
    const spaceBelow = vh - rect.bottom - gap - 6;
    const hardMax = Math.max(160, Math.round(vh * 0.6));

    const preferAbove = spaceAbove >= 170 || spaceAbove >= spaceBelow;
    const room = preferAbove ? spaceAbove : spaceBelow;
    const maxH = Math.max(150, Math.min(room, hardMax));
    card.style.maxHeight = Math.round(maxH) + 'px';

    const ch = card.offsetHeight || 180;
    let top = preferAbove ? rect.top - ch - gap : rect.bottom + gap;
    top = Math.max(6, Math.min(top, vh - ch - 6));

    rootEl.style.left = Math.round(left) + 'px';
    rootEl.style.top = Math.round(top) + 'px';
  }

  function mountCard(card, rect) {
    ensureHost();
    const old = rootEl.querySelector('.card');
    if (old) old.remove();
    rootEl.appendChild(card);
    cardEl = card;
    placePanel(rect);
  }

  function toast(text, ms) {
    if (toastEl) toastEl.remove();
    ensureHost();
    toastEl = document.createElement('div');
    toastEl.className = 'toast';
    toastEl.textContent = text;
    const s = hostEl.shadowRoot;
    s.appendChild(toastEl);
    const vw = window.innerWidth;
    toastEl.style.left = Math.round((vw - toastEl.offsetWidth) / 2) + 'px';
    toastEl.style.top = '20px';
    setTimeout(() => {
      if (toastEl) { toastEl.remove(); toastEl = null; }
    }, ms || 2000);
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function makeClose(host) {
    const b = el('button', 'close', '✕');
    b.title = '关闭 (Esc)';
    b.addEventListener('click', (e) => { e.stopPropagation(); hidePanel(); });
    host.appendChild(b);
    return b;
  }

  function speak(text) {
    try {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'en-US';
      u.rate = 0.92;
      const vs = speechSynthesis.getVoices() || [];
      const en = vs.find((v) => /en[-_]US/i.test(v.lang)) || vs.find((v) => /^en/i.test(v.lang));
      if (en) u.voice = en;
      speechSynthesis.cancel();
      speechSynthesis.speak(u);
    } catch (_) { /* 有些网站禁用了语音 */ }
  }

  /* ===================== 各类卡片 ===================== */

  function cardShell() {
    const card = el('div', 'card');
    return card;
  }

  function footerWith(buttons) {
    const f = el('div', 'footer');
    buttons.forEach((b) => b && f.appendChild(b));
    return f;
  }

  function renderLoading(rect, title) {
    const card = cardShell();
    makeClose(card);
    const head = el('div', 'head');
    head.appendChild(el('span', 'word', title || '查询中'));
    card.appendChild(head);
    const body = el('div', 'body');
    const box = el('div', 'loading');
    const t = el('div', 'loading-t');
    t.appendChild(el('span', 'dot'));
    t.appendChild(el('span', null, '本地模型正在思考…'));
    box.appendChild(t);
    [100, 86, 64].forEach((w) => {
      const sk = el('div', 'sk');
      sk.style.width = w + '%';
      box.appendChild(sk);
    });
    body.appendChild(box);
    card.appendChild(body);
    mountCard(card, rect);
  }

  function renderError(rect, title, message, hint) {
    const card = cardShell();
    makeClose(card);
    const head = el('div', 'head');
    head.appendChild(el('span', 'word', title || '出错了'));
    card.appendChild(head);
    const body = el('div', 'body');
    body.appendChild(el('div', 'err', message || '未知错误'));
    if (hint) body.appendChild(el('div', 'hint', hint));
    card.appendChild(body);
    mountCard(card, rect);
  }

  /* ---- 词典结果卡片 ---- */
  function renderDict(rect, res) {
    const e = res.entry || {};
    const card = cardShell();
    makeClose(card);

    const head = el('div', 'head');
    head.appendChild(el('span', 'word', e.word || res.word));
    if (e.phonetic) head.appendChild(el('span', 'phon', e.phonetic));
    const spk = el('button', 'spk', '🔊');
    spk.title = '朗读';
    spk.addEventListener('click', (ev) => { ev.stopPropagation(); speak(e.word || res.word); });
    head.appendChild(spk);
    card.appendChild(head);

    const body = el('div', 'body');
    body.appendChild(el('div', 'divider'));

    const meanings = e.translation || [];
    if (meanings.length) {
      meanings.forEach((line) => {
        const m = line.match(/^([a-z]{1,6}\.\s*(?:&\s*[a-z]{1,6}\.\s*)?)(.+)$/i);
        const row = el('div', 'm-line');
        if (m) {
          row.appendChild(el('span', 'pos', m[1].trim()));
          row.appendChild(el('span', 'm-txt', m[2].trim()));
        } else {
          row.appendChild(el('span', 'm-txt', line));
        }
        body.appendChild(row);
      });
    } else {
      body.appendChild(el('div', 'muted', '词库没有给出中文释义'));
    }

    if (e.definition && e.definition.length) {
      body.appendChild(el('div', 'divider'));
      e.definition.slice(0, 2).forEach((d) => {
        body.appendChild(el('div', 'en-def', d));
      });
    }

    const formPairs = Object.entries(e.exchange || {});
    if (formPairs.length) {
      body.appendChild(el('div', 'divider'));
      const wrap = el('div');
      formPairs.slice(0, 6).forEach(([k, v]) => {
        wrap.appendChild(el('span', 'chip soft', `${k} ${v}`));
      });
      body.appendChild(wrap);
    }

    if (e.matched_form) {
      body.appendChild(el('div', 'divider'));
      body.appendChild(el('div', 'muted', `「${e.matched_form}」是 ${e.word} 的变形，已自动查原形`));
    }

    if (e.tags && e.tags.length) {
      const wrap = el('div');
      e.tags.slice(0, 6).forEach((t) => wrap.appendChild(el('span', 'chip', t.toUpperCase())));
      body.appendChild(wrap);
    }

    card.appendChild(body);

    // 保存 / AI
    const saveBtn = el('button', 'btn primary', '⭐ 保存单词');
    const aiBtn = el('button', 'btn', '🤖 AI 详解');
    aiBtn.style.display = (state.settings && state.settings.showAiButton === false) ? 'none' : '';

    const payload = {
      word: e.word || res.word,
      phonetic: e.phonetic || '',
      meaning: (meanings || []).join('；').slice(0, 400),
      context: extractContext(),
      site: location.hostname,
      title: document.title
    };
    saveBtn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      saveBtn.disabled = true;
      saveBtn.textContent = '保存中…';
      const r = await send({ type: 'save', payload });
      if (r && r.ok) {
        saveBtn.classList.add('done');
        saveBtn.textContent = r.is_new ? '✓ 已存入 · 卡片生成中' : '✓ 已存在 · 卡片更新中';
        toast(r.is_new ? '已存入生词本，Anki 卡片正在后台生成…' : '已在生词本，卡片已更新', 2600);
      } else {
        saveBtn.disabled = false;
        saveBtn.textContent = '⭐ 保存单词';
        toast((r && r.error) || '保存失败', 3200);
      }
    });

    aiBtn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      askAiWord(payload.word, state.anchor || rect);
    });

    card.appendChild(footerWith([saveBtn, aiBtn, (() => { const sp = el('span', 'spacer'); return sp; })(),
      el('span', 'tag', '离线词库')]));
    mountCard(card, rect);
    state.card = { type: 'word', word: payload.word, meaning: payload.meaning, data: e };
  }

  /* ---- AI 解释的单词卡片 ---- */
  function renderAiWord(rect, word, ai) {
    const card = cardShell();
    makeClose(card);

    const head = el('div', 'head');
    head.appendChild(el('span', 'word', word));
    if (ai.phonetic) head.appendChild(el('span', 'phon', ai.phonetic));
    const spk = el('button', 'spk', '🔊');
    spk.addEventListener('click', (ev) => { ev.stopPropagation(); speak(word); });
    head.appendChild(spk);
    card.appendChild(head);

    const body = el('div', 'body');
    body.appendChild(el('div', 'divider'));

    if (ai.raw) {
      body.appendChild(el('div', null, ai.raw));
    } else {
      (ai.meanings || []).forEach((m) => {
        const row = el('div', 'm-line');
        if (m.pos) row.appendChild(el('span', 'pos', m.pos));
        row.appendChild(el('span', 'm-txt', m.meaning || ''));
        body.appendChild(row);
      });
      if (ai.example) {
        const sec = el('div', 'sec');
        sec.appendChild(el('div', 'sec-t', '例句'));
        sec.appendChild(el('div', null, ai.example));
        if (ai.example_cn) sec.appendChild(el('div', 'muted', ai.example_cn));
        body.appendChild(sec);
      }
      if (ai.memory) {
        const sec = el('div', 'sec');
        sec.appendChild(el('div', 'sec-t', '记忆'));
        sec.appendChild(el('div', null, ai.memory));
        body.appendChild(sec);
      }
    }
    card.appendChild(body);

    const meaning = ai.raw
      ? String(ai.raw).slice(0, 300)
      : (ai.meanings || []).map((m) => `${m.pos || ''} ${m.meaning}`).join('；').slice(0, 400);
    const payload = {
      word,
      phonetic: ai.phonetic || '',
      meaning,
      context: extractContext(),
      site: location.hostname,
      title: document.title
    };
    const saveBtn = el('button', 'btn primary', '⭐ 保存单词');
    saveBtn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      saveBtn.disabled = true;
      const r = await send({ type: 'save', payload });
      if (r && r.ok) {
        saveBtn.classList.add('done');
        saveBtn.textContent = r.is_new ? '✓ 已存入 · 卡片生成中' : '✓ 已存在 · 卡片更新中';
        toast(r.is_new ? '已存入生词本，Anki 卡片正在后台生成…' : '已在生词本，卡片已更新', 2600);
      } else {
        saveBtn.disabled = false;
        toast((r && r.error) || '保存失败', 3200);
      }
    });
    card.appendChild(footerWith([saveBtn, el('span', 'spacer'),
      el('span', 'tag', ai.model ? 'AI · ' + ai.model : 'AI')]));
    mountCard(card, rect);
  }

  /* ---- 句子解释卡片 ---- */
  function renderSentence(rect, text, ai) {
    const card = cardShell();
    makeClose(card);

    const head = el('div', 'head');
    head.appendChild(el('span', 'word', '句子讲解'));
    const spk = el('button', 'spk', '🔊');
    spk.title = '朗读原句';
    spk.addEventListener('click', (ev) => { ev.stopPropagation(); speak(text); });
    head.appendChild(spk);
    card.appendChild(head);

    const body = el('div', 'body');

    if (ai.raw) {
      body.appendChild(el('div', null, ai.raw));
    } else {
      const t = el('div', 'sec');
      t.appendChild(el('div', 'sec-t', '中文翻译'));
      t.appendChild(el('div', 'trans', ai.translation || '（模型没有给出译文）'));
      body.appendChild(t);

      if (ai.grammar) {
        const g = el('div', 'sec');
        g.appendChild(el('div', 'sec-t', '结构与难点'));
        g.appendChild(el('div', null, ai.grammar));
        body.appendChild(g);
      }

      if (ai.keywords && ai.keywords.length) {
        const k = el('div', 'sec');
        k.appendChild(el('div', 'sec-t', '重点词汇'));
        ai.keywords.forEach((kw) => {
          const row = el('div', 'kv');
          row.appendChild(el('b', null, kw.word || ''));
          row.appendChild(el('span', null, kw.meaning || ''));
          k.appendChild(row);
        });
        body.appendChild(k);
      }

      if (ai.usage) {
        const u = el('div', 'sec');
        u.appendChild(el('div', 'sec-t', '用法与语气'));
        u.appendChild(el('div', null, ai.usage));
        body.appendChild(u);
      }
    }

    card.appendChild(body);

    const copyBtn = el('button', 'btn', '📋 复制译文');
    copyBtn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      const txt = ai.translation || ai.raw || '';
      try {
        await navigator.clipboard.writeText(txt);
        copyBtn.textContent = '✓ 已复制';
        setTimeout(() => { copyBtn.textContent = '📋 复制译文'; }, 1500);
      } catch (_) {
        toast('复制失败，请手动选中');
      }
    });

    const retryBtn = el('button', 'btn', '↻ 重新解释');
    retryBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      askAiSentence(text, state.anchor || rect);
    });

    card.appendChild(footerWith([copyBtn, retryBtn, el('span', 'spacer'),
      el('span', 'tag', ai.model ? 'AI · ' + ai.model : 'AI')]));
    mountCard(card, rect);
  }

  /* ===================== 与后台通信 ===================== */
  function send(msg) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(msg, (res) => {
          if (chrome.runtime.lastError) {
            resolve({ ok: false, error: String(chrome.runtime.lastError.message) });
          } else {
            resolve(res || { ok: false, error: '后台没有响应' });
          }
        });
      } catch (e) {
        resolve({ ok: false, error: '扩展已更新，请刷新页面后重试。' });
      }
    });
  }

  /* ===================== 取词 / 取句 ===================== */

  function isEditable(node) {
    let n = node;
    while (n && n.nodeType === 1) {
      const tag = n.tagName;
      if (SKIP_TAGS.has(tag)) return true;
      if (n.isContentEditable) return true;
      n = n.parentElement;
    }
    return false;
  }

  function rangeAtPoint(x, y) {
    if (document.caretRangeFromPoint) return document.caretRangeFromPoint(x, y);
    if (document.caretPositionFromPoint) {
      const p = document.caretPositionFromPoint(x, y);
      if (!p) return null;
      const r = document.createRange();
      r.setStart(p.offsetNode, p.offset);
      r.setEnd(p.offsetNode, p.offset);
      return r;
    }
    return null;
  }

  const isWordChar = (c) => /[A-Za-z\u00C0-\u024F'’\-]/.test(c);

  /** 双击取词：返回 {word, rect} */
  function wordFromPoint(x, y) {
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed) {
      const t = sel.toString().trim();
      if (WORD_RE.test(t) && t.indexOf(' ') < 0) {
        const r = sel.getRangeAt(0).getBoundingClientRect();
        if (r && (r.width || r.height)) return { word: t, rect: toRect(r) };
      }
    }
    const range = rangeAtPoint(x, y);
    if (!range) return null;
    const node = range.startContainer;
    if (!node || node.nodeType !== 3) return null;
    const text = node.data || '';
    let s = range.startOffset;
    let e = range.startOffset;
    while (s > 0 && isWordChar(text[s - 1])) s--;
    while (e < text.length && isWordChar(text[e])) e++;
    let word = text.slice(s, e).replace(/^[-'’]+|[-'’]+$/g, '');
    if (!word || !WORD_RE.test(word) || word.length > 45) return null;

    let rect = null;
    try {
      const r = document.createRange();
      r.setStart(node, s);
      r.setEnd(node, Math.min(e, text.length));
      rect = toRect(r.getBoundingClientRect());
    } catch (_) { /* ignore */ }
    if (!rect || (!rect.width && !rect.height)) rect = { left: x, top: y, right: x, bottom: y, width: 0, height: 0 };
    return { word, rect };
  }

  function toRect(r) {
    return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
  }

  /** 取选区上下文（用于让模型/释义更贴语境） */
  function extractContext() {
    try {
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed && sel.rangeCount) {
        let node = sel.getRangeAt(0).startContainer;
        if (node && node.nodeType === 3) node = node.parentElement;
        let block = node;
        while (block && block !== document.body) {
          const txt = (block.innerText || '').trim();
          if (txt.length > 40) return txt.slice(0, 400);
          block = block.parentElement;
        }
      }
    } catch (_) { /* ignore */ }
    return '';
  }

  function selectionInfo() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
    const text = sel.toString().replace(/\s+/g, ' ').trim();
    if (!text) return null;
    // 至少两个英文单词才算"句子"
    const wordCount = (text.match(/[A-Za-z\u00C0-\u024F']+/g) || []).length;
    const cjkCount = (text.match(/[\u4e00-\u9fa5]/g) || []).length;
    if (cjkCount > wordCount) return null;   // 选的是中文，不处理
    if (wordCount < 2 && text.length < 8) return null;
    if (text.length > 600) return { text: text.slice(0, 600) + '…', rect: toRect(sel.getRangeAt(0).getBoundingClientRect()) };
    return { text, rect: toRect(sel.getRangeAt(0).getBoundingClientRect()), wordCount };
  }

  /* ===================== 业务流程 ===================== */

  async function doWordLookup(word, rect, context) {
    const myId = ++state.lastRequestId;
    state.busy = true;
    state.anchor = rect;
    renderLoading(rect, word);

    const res = await send({ type: 'word', word, context: context || '' });
    if (myId !== state.lastRequestId) return;
    state.busy = false;

    if (!res || res.ok === false) {
      if (res && res.offline) {
        renderError(rect, word, res.error, '启动方法：双击项目文件夹里的「启动 EdgeEnglish.bat」');
      } else {
        renderError(rect, word, (res && res.error) || '查询失败');
      }
      return;
    }
    if (res.found) {
      renderDict(rect, res);
      if (state.settings && state.settings.autoSpeak) speak(res.entry && res.entry.word);
      return;
    }
    if (res.ai) {
      renderAiWord(rect, res.word || word, res.ai);
      return;
    }
    renderError(rect, word, '词库没有这个词，AI 也没有给出解释。');
  }

  async function askAiWord(word, rect) {
    const myId = ++state.lastRequestId;
    state.busy = true;
    state.anchor = rect;
    renderLoading(rect, word + ' · AI 详解');
    const res = await send({ type: 'explain', text: word, mode: 'word', context: extractContext() });
    if (myId !== state.lastRequestId) return;
    state.busy = false;
    if (!res || res.ok === false) {
      renderError(rect, word, (res && res.error) || 'AI 解释失败');
      return;
    }
    renderAiWord(rect, word, res);
  }

  async function askAiSentence(text, rect) {
    const myId = ++state.lastRequestId;
    state.busy = true;
    state.anchor = rect;
    renderLoading(rect, '句子讲解');
    const res = await send({ type: 'explain', text, mode: 'sentence', context: extractContext() });
    if (myId !== state.lastRequestId) return;
    state.busy = false;
    if (!res || res.ok === false) {
      renderError(rect, '句子讲解', (res && res.error) || '解释失败',
        '第一次调用模型会慢几秒，可以再点一次试试。');
      return;
    }
    renderSentence(rect, text, res);
  }

  /* ===================== 事件绑定 ===================== */

  function targetOk(ev) {
    const t = ev.target;
    if (!t) return false;
    if (isEditable(t)) return false;
    return true;
  }

  function onDblClick(ev) {
    if (!state.enabled || !targetOk(ev)) return;
    if (ev.button !== 0) return;
    const hit = wordFromPoint(ev.clientX, ev.clientY);
    if (!hit) return;
    state.lastWordAt = Date.now();
    doWordLookup(hit.word, hit.rect, extractContext());
  }

  function onMouseUp(ev) {
    if (!state.enabled) return;
    if (Date.now() - state.lastWordAt < 350) return;
    // 点在悬浮框外，且已有面板 → 先关掉
    if (ev.target && hostEl && (ev.target === hostEl || hostEl.contains(ev.target))) return;

    // 必须等浏览器把选区更新完
    setTimeout(() => {
      const info = selectionInfo();
      if (!info || !info.text) return;
      if (!state.enabled) return;
      if (Date.now() - state.lastWordAt < 350) return;
      askAiSentence(info.text, info.rect);
    }, 30);
  }

  function onKeyDown(ev) {
    if (ev.key === 'Escape') hidePanel();
  }

  function onDocMouseDown(ev) {
    if (!cardEl) return;
    const path = ev.composedPath ? ev.composedPath() : [];
    if (path.indexOf(hostEl) >= 0) return;
    // 点空白处收起
    hidePanel();
  }

  let rafPending = false;
  function onViewportChange() {
    if (!cardEl || !state.anchor) return;
    if (rafPending) return;
    rafPending = true;
    requestAnimationFrame(() => {
      rafPending = false;
      placePanel(state.anchor);
      // 锚点跑出视口就收起
      const a = state.anchor;
      if (a.bottom < -40 || a.top > window.innerHeight + 40) hidePanel();
    });
  }

  function bind() {
    document.addEventListener('dblclick', onDblClick, true);
    document.addEventListener('mouseup', onMouseUp, true);
    document.addEventListener('keydown', onKeyDown, true);
    document.addEventListener('mousedown', onDocMouseDown, true);
    window.addEventListener('scroll', onViewportChange, { passive: true, capture: true });
    window.addEventListener('resize', onViewportChange, { passive: true });
  }

  /* ===================== 启用状态 ===================== */
  async function refreshEnabled() {
    const res = await send({ type: 'siteStatus', url: location.href });
    if (res && res.ok) {
      state.enabled = !!res.enabled;
      state.settings = res.settings;
    }
    if (!state.enabled) hidePanel();
  }

  // 后台改设置（比如在弹窗里开了本站）后立即生效
  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'local' && changes.settings) refreshEnabled();
    });
  } catch (_) { /* ignore */ }

  // 右键菜单触发的解释
  try {
    chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
      if (msg && msg.type === 'explainSelection') {
        const info = selectionInfo();
        const rect = info ? info.rect : { left: 40, top: 80, right: 40, bottom: 80, width: 0, height: 0 };
        askAiSentence(msg.text || (info && info.text) || '', rect);
        sendResponse({ ok: true });
      }
      return false;
    });
  } catch (_) { /* ignore */ }

  /* ===================== 启动 ===================== */
  function boot() {
    bind();
    refreshEnabled();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }

  // 页面切换（SPA）时权重不用重置，监听保持即可
})();

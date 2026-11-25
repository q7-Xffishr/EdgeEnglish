/**
 * 端到端测试：启动真实 Edge（无头）加载扩展，用 CDP 模拟双击 / 拖选 / 开关，
 * 检查悬浮框、释义、保存、句子讲解、网站开关是否真的按预期工作。
 *
 *   node tools/e2e_test.mjs
 *
 * 注：需要能启动浏览器进程（会用到命名管道），在受限沙箱下需更高权限。
 */
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const ROOT = resolve(HERE, '..');
const EXT = join(ROOT, 'extension');
const PAGE = pathToFileURL(join(HERE, 'testpage.html')).href;
const PORT = 9333;
const PROFILE = join(ROOT, '.edgetest');
const SHOTS = join(ROOT, 'logs');

const EDGE_PATHS = [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
];

const results = [];
const ok = (name, pass, detail = '') => {
  results.push({ name, pass: !!pass, detail });
  console.log(`${pass ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------------- CDP 客户端 ---------------- */
class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.contexts = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
        return;
      }
      if (msg.method === 'Runtime.executionContextCreated' && msg.params) {
        this.contexts.push(msg.params.context);
      }
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    this.ws.send(JSON.stringify(payload));
    return new Promise((res, rej) => {
      this.pending.set(id, { resolve: res, reject: rej });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          rej(new Error('CDP 超时: ' + method));
        }
      }, 120000);
    });
  }
}

async function connect(url) {
  const ws = new WebSocket(url);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true });
    ws.addEventListener('error', rej, { once: true });
    setTimeout(() => rej(new Error('WS 连接超时')), 15000);
  });
  return new CDP(ws);
}

function launchEdge() {
  const exe = EDGE_PATHS.find((p) => existsSync(p));
  if (!exe) throw new Error('找不到 msedge.exe');
  try { rmSync(PROFILE, { recursive: true, force: true }); } catch {}
  const args = [
    '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    '--window-size=1100,760',
    `--user-data-dir=${PROFILE}`,
    `--load-extension=${EXT}`,
    `--disable-extensions-except=${EXT}`,
    `--remote-debugging-port=${PORT}`,
    '--remote-allow-origins=*',
    'about:blank',
  ];
  const child = spawn(exe, args, { stdio: 'ignore' });
  child.on('error', (e) => console.log('[edge] 启动失败', e.message));
  return child;
}

async function waitForPort(timeoutMs = 40000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return await r.json();
    } catch {}
    await sleep(300);
  }
  throw new Error('调试端口没起来，Edge 可能启动失败（沙箱限制？）');
}

/* ================= 主流程 ================= */
const edge = launchEdge();
let exitCode = 2;
let cdp = null;

try {
  const ver = await waitForPort();
  console.log(`浏览器: ${ver.Browser}\n`);
  cdp = await connect(ver.webSocketDebuggerUrl);

  const { targetId } = await cdp.send('Target.createTarget', { url: PAGE });
  const { sessionId: S } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
  await cdp.send('Runtime.enable', {}, S);
  await cdp.send('Page.enable', {}, S);
  await sleep(3500);

  const evalJs = async (expression) => {
    const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, S);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text + ' ' + (r.exceptionDetails.exception?.description || '') };
    return r.result.value;
  };

  const scrollTo = async (y) => {
    await evalJs(`window.scrollTo(0, ${y}); 'ok'`);
    await sleep(350);
  };
  const wordRect = async (id) => evalJs(`(()=>{
    const el = document.getElementById('${id}');
    const r = el.getBoundingClientRect();
    return {x: r.left + r.width/2, y: r.top + r.height/2, top: r.top, bottom: r.bottom, left: r.left, right: r.right, vh: innerHeight};
  })()`);

  const mouseClick = async (x, y, count) => {
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: count, buttons: 1 }, S);
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: count, buttons: 0 }, S);
  };

  const panel = async () => evalJs(`(()=>{
    const host = document.getElementById('__edge_english_host__');
    const card = host && host.shadowRoot && host.shadowRoot.querySelector('.card');
    if (!card) return null;
    const r = card.getBoundingClientRect();
    return {
      text: card.innerText.replace(/\\n+/g,' \\u00b7 ').trim(),
      word: (card.querySelector('.word')||{}).textContent || '',
      phon: (card.querySelector('.phon')||{}).textContent || '',
      trans: (card.querySelector('.trans')||{}).textContent || '',
      lines: [...card.querySelectorAll('.m-line')].map(n=>n.innerText.replace(/\\n/g,'')),
      buttons: [...card.querySelectorAll('.btn')].map(b=>b.textContent.trim()),
      top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left),
      loading: !!card.querySelector('.loading'), err: (card.querySelector('.err')||{}).textContent || '',
      vh: innerHeight, vw: innerWidth,
    };
  })()`);

  const closePanel = async () => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }, S);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }, S);
    await sleep(300);
  };

  /* ---------- 1. 双击查词，框应在单词上方 ---------- */
  await scrollTo(280);
  const box = await wordRect('target');
  console.log(`      单词位置 top=${Math.round(box.top)} 视口高=${box.vh}`);
  await mouseClick(box.x, box.y, 1);
  await mouseClick(box.x, box.y, 2);
  await sleep(1500);

  let p = await panel();
  ok('双击英文单词 → 悬浮框弹出', !!p, p ? p.word + ' ' + p.phon : '没弹出');
  ok('扩展已注入页面（宿主节点存在）',
    await evalJs(`!!document.getElementById('__edge_english_host__')`), '');
  if (p) {
    ok('释义正确（postpone = 延期/推迟）', /延期|推迟|延后|延迟/.test(p.text), p.lines.join(' / ').slice(0, 70));
    ok('显示音标', !!p.phon, p.phon);
    ok('有「保存单词」按钮', p.buttons.some((b) => /保存/.test(b)), p.buttons.join(' | '));
    ok('悬浮框在单词上方', p.bottom <= Math.round(box.top) + 2,
      `框底 ${p.bottom} ≤ 单词顶 ${Math.round(box.top)}`);

    const st = await evalJs(`(()=>{
      const card = document.getElementById('__edge_english_host__').shadowRoot.querySelector('.card');
      const cs = getComputedStyle(card);
      return {radius: cs.borderTopLeftRadius, bg: cs.backgroundColor, font: cs.fontFamily, blur: cs.backdropFilter, z: getComputedStyle(document.getElementById('__edge_english_host__')).zIndex};
    })()`);
    ok('半透明背景 + 圆角', /px/.test(st.radius) && /rgba\(.+0\.\d+\)/.test(st.bg), `${st.radius} ${st.bg} blur=${st.blur}`);
    ok('标准字体（Segoe UI / 微软雅黑）', /Segoe UI/.test(st.font) && /Microsoft YaHei/.test(st.font), st.font.slice(0, 70));

    await cdp.send('Page.captureScreenshot', { format: 'png' }, S).then((r) => {
      mkdirSync(SHOTS, { recursive: true });
      writeFileSync(join(SHOTS, 'e2e-word.png'), Buffer.from(r.data, 'base64'));
    }).catch(() => {});
  }

  /* ---------- 2. 点保存 → 写入 Excel ---------- */
  const healthBefore = await fetch('http://127.0.0.1:8766/health').then((r) => r.json());
  await evalJs(`(()=>{
    const card = document.getElementById('__edge_english_host__').shadowRoot.querySelector('.card');
    const btn = [...card.querySelectorAll('.btn')].find(b=>/保存/.test(b.textContent));
    btn && btn.click();
    return !!btn;
  })()`);
  await sleep(2000);
  const healthAfter = await fetch('http://127.0.0.1:8766/health').then((r) => r.json());
  const btnTextEarly = await evalJs(`(()=>{
    const card = document.getElementById('__edge_english_host__').shadowRoot.querySelector('.card');
    return [...card.querySelectorAll('.btn')].map(b=>b.textContent.trim()).join(' | ');
  })()`) || '';
  const savedFeedback = /已存入|已保存|已有|已在|已存在|卡片生成|卡片更新/.test(btnTextEarly);
  ok('保存生效（新词 +1 行 / 旧词次数 +1）',
    savedFeedback && healthAfter.xlsx.rows >= healthBefore.xlsx.rows,
    `Excel ${healthBefore.xlsx.rows} → ${healthAfter.xlsx.rows} 个单词；按钮：${btnTextEarly}`);
  ok('按钮给出「已保存」反馈', savedFeedback, btnTextEarly);

  // 保存后后台应该开始给他的生词做卡片
  await sleep(1500);
  const ankiAfter = await fetch('http://127.0.0.1:8766/anki/status').then((r) => r.json()).catch(() => null);
  ok('保存后进入了卡片队列', !!ankiAfter && (ankiAfter.queue > 0 || !!ankiAfter.running ||
      (ankiAfter.cards && ankiAfter.cards.total > 0)),
    ankiAfter ? `cards=${JSON.stringify(ankiAfter.cards)} queue=${ankiAfter.queue}` : '拿不到状态');

  /* ---------- 3. 划选句子 → 中文讲解 ---------- */
  await closePanel();
  const p2 = await evalJs(`(()=>{
    const el = document.getElementById('p2');
    el.scrollIntoView({block:'center'});
    const r = el.getBoundingClientRect();
    return {left: r.left + 2, right: r.left + Math.min(r.width - 8, 520), y: r.top + 14};
  })()`);
  await sleep(400);

  await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p2.left, y: p2.y, button: 'left', clickCount: 1, buttons: 1 }, S);
  for (let i = 1; i <= 6; i++) {
    await cdp.send('Input.dispatchMouseEvent', {
      type: 'mouseMoved',
      x: p2.left + ((p2.right - p2.left) * i) / 6,
      y: p2.y,
      button: 'left',
      buttons: 1,
    }, S);
    await sleep(40);
  }
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p2.right, y: p2.y, button: 'left', clickCount: 1, buttons: 0 }, S);

  const selText = await evalJs(`window.getSelection().toString().trim()`);
  console.log(`      选中文本: "${String(selText).slice(0, 70)}"`);

  let p2panel = null;
  for (let i = 0; i < 45; i++) {
    await sleep(1000);
    p2panel = await panel();
    if (p2panel && !p2panel.loading) break;
  }
  ok('划选英文句子 → 讲解框弹出', !!p2panel, p2panel ? p2panel.word : '无面板');
  if (p2panel) {
    ok('给出中文译文', !!p2panel.trans && /[\u4e00-\u9fa5]/.test(p2panel.trans),
      (p2panel.trans || '').slice(0, 80));
    ok('讲解内容有结构/词汇分析', /结构|重点|用法|grammar/i.test(p2panel.text) || p2panel.text.length > 60, '');
    ok('无报错提示', !p2panel.err, p2panel.err || '');

    await cdp.send('Page.captureScreenshot', { format: 'png' }, S).then((r) => {
      mkdirSync(SHOTS, { recursive: true });
      writeFileSync(join(SHOTS, 'e2e-sentence.png'), Buffer.from(r.data, 'base64'));
    }).catch(() => {});
  }

  /* ---------- 4. Esc 关闭 ---------- */
  await closePanel();
  ok('Esc 可关闭悬浮框', (await panel()) === null, '');

  /* ---------- 5. 找扩展 ID（从内容脚本的隔离世界） ---------- */
  const extId = (cdp.contexts.find((c) => c.origin && c.origin.startsWith('chrome-extension://'))?.origin || '')
    .replace('chrome-extension://', '');
  ok('识别到扩展 ID', /^[a-p]{32}$/.test(extId), extId);

  /* ---------- 6. 关掉本站开关 → 不再响应 ---------- */
  if (/^[a-p]{32}$/.test(extId)) {
    const { targetId: optId } = await cdp.send('Target.createTarget', { url: `chrome-extension://${extId}/options.html` });
    const { sessionId: OS } = await cdp.send('Target.attachToTarget', { targetId: optId, flatten: true });
    await cdp.send('Runtime.enable', {}, OS);
    await sleep(1200);

    const setRes = await cdp.send('Runtime.evaluate', {
      expression: `new Promise(res=>{
        chrome.storage.local.get('settings').then(g=>{
          const s = Object.assign({enabled:true,mode:'all',blockedHosts:[],allowedHosts:[]}, g.settings||{});
          s.blockedHosts = ['file'];
          chrome.storage.local.set({settings:s}).then(()=>res(JSON.stringify(s)));
        });
      })`,
      returnByValue: true,
      awaitPromise: true,
    }, OS);
    ok('写入「本站停用」设置', !setRes.exceptionDetails, String(setRes.result?.value).slice(0, 90));

    await cdp.send('Target.closeTarget', { targetId: optId });

    await cdp.send('Page.reload', {}, S);
    await sleep(3500);
    await scrollTo(280);
    const b2 = await wordRect('target');
    await mouseClick(b2.x, b2.y, 1);
    await mouseClick(b2.x, b2.y, 2);
    await sleep(1800);
    const disabledPanel = await panel();
    ok('关掉本站开关后不再弹出', disabledPanel === null, disabledPanel ? '仍然弹出了：' + disabledPanel.word : '已静默');

    /* ---------- 7. 恢复启用 ---------- */
    const { targetId: optId2 } = await cdp.send('Target.createTarget', { url: `chrome-extension://${extId}/options.html` });
    const { sessionId: OS2 } = await cdp.send('Target.attachToTarget', { targetId: optId2, flatten: true });
    await cdp.send('Runtime.enable', {}, OS2);
    await sleep(1000);
    await cdp.send('Runtime.evaluate', {
      expression: `new Promise(res=>{
        chrome.storage.local.get('settings').then(g=>{
          const s = Object.assign({}, g.settings||{}); s.blockedHosts = [];
          chrome.storage.local.set({settings:s}).then(()=>res('ok'));
        });
      })`,
      returnByValue: true,
      awaitPromise: true,
    }, OS2);
    await cdp.send('Target.closeTarget', { targetId: optId2 });

    await cdp.send('Page.reload', {}, S);
    await sleep(3500);
    await scrollTo(280);
    const b3 = await wordRect('target');
    await mouseClick(b3.x, b3.y, 1);
    await mouseClick(b3.x, b3.y, 2);
    await sleep(1500);
    ok('重新开启后恢复响应', !!(await panel()), '');
  }

  /* ---------- 8. 页面结构没被破坏 ---------- */
  ok('未破坏网页原有结构',
    await evalJs(`!!document.getElementById('p1') && !!document.getElementById('p2') && document.querySelectorAll('[id=__edge_english_host__]').length === 1`),
    '');

  const pass = results.filter((r) => r.pass).length;
  console.log('\n──────────────────────────────');
  console.log(`通过 ${pass}/${results.length}`);
  if (pass !== results.length) {
    console.log('失败项：');
    results.filter((r) => !r.pass).forEach((r) => console.log('  ✗', r.name, r.detail));
  }
  exitCode = pass === results.length ? 0 : 2;
} catch (e) {
  console.log('\n[异常]', e.message);
  exitCode = 1;
} finally {
  try { await cdp?.send('Browser.close'); } catch {}
  try { edge.kill(); } catch {}
  await sleep(800);
  try { rmSync(PROFILE, { recursive: true, force: true, maxRetries: 3 }); } catch {}
  process.exit(exitCode);
}

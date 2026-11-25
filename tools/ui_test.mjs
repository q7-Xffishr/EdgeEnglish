/**
 * 界面测试：打开扩展的弹窗页和设置页，检查渲染、状态读取、开关按钮是否正常。
 *   node tools/ui_test.mjs
 */
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const ROOT = resolve(HERE, '..');
const EXT = join(ROOT, 'extension');
const PORT = 9334;
const PROFILE = join(ROOT, '.edgetest2');

const EDGE_PATHS = [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
];

const results = [];
const ok = (n, p, d = '') => {
  results.push({ n, p: !!p, d });
  console.log(`${p ? 'PASS' : 'FAIL'}  ${n}${d ? '  ' + d : ''}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.consoleErrors = []; this.contexts = [];
    ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { resolve: r, reject: j } = this.pending.get(m.id);
        this.pending.delete(m.id);
        m.error ? j(new Error(JSON.stringify(m.error))) : r(m.result);
        return;
      }
      if (m.method === 'Runtime.executionContextCreated' && m.params) {
        this.contexts.push(m.params.context);
      }
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        this.consoleErrors.push((m.params.args || []).map((a) => a.value ?? a.description).join(' '));
      }
      if (m.method === 'Runtime.exceptionThrown') {
        this.consoleErrors.push('EXCEPTION: ' + (m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text));
      }
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    this.ws.send(JSON.stringify(payload));
    return new Promise((r, j) => {
      this.pending.set(id, { resolve: r, reject: j });
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); j(new Error('超时 ' + method)); } }, 60000);
    });
  }
}

const exe = EDGE_PATHS.find((p) => existsSync(p));
try { rmSync(PROFILE, { recursive: true, force: true }); } catch {}
const edge = spawn(exe, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--window-size=1000,760',
  `--user-data-dir=${PROFILE}`,
  `--load-extension=${EXT}`, `--disable-extensions-except=${EXT}`,
  `--remote-debugging-port=${PORT}`, '--remote-allow-origins=*',
  'about:blank',
], { stdio: 'ignore' });

let code = 2;
let cdp = null;

try {
  let ver = null;
  for (let i = 0; i < 100; i++) {
    try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) { ver = await r.json(); break; } } catch {}
    await sleep(300);
  }
  if (!ver) throw new Error('Edge 没起来');

  const ws = new WebSocket(ver.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener('open', res, { once: true }); ws.addEventListener('error', rej, { once: true }); });
  cdp = new CDP(ws);

  // 扩展 ID：加载一个带内容脚本的页面，从内容脚本的隔离世界 origin 里取
  const { targetId: probeId } = await cdp.send('Target.createTarget', {
    url: new URL('testpage.html', import.meta.url).href,
  });
  const { sessionId: PS } = await cdp.send('Target.attachToTarget', { targetId: probeId, flatten: true });
  await cdp.send('Runtime.enable', {}, PS);
  await sleep(3000);
  let extId = '';
  const extCtx = cdp.contexts.find((c) => c.origin && c.origin.startsWith('chrome-extension://'));
  if (extCtx) extId = extCtx.origin.replace('chrome-extension://', '');
  await cdp.send('Target.closeTarget', { targetId: probeId });

  ok('找到扩展 ID', /^[a-p]{32}$/.test(extId), extId);
  if (!extId) throw new Error('拿不到扩展 ID');

  const openPage = async (path) => {
    const { targetId } = await cdp.send('Target.createTarget', { url: `chrome-extension://${extId}/${path}` });
    const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
    await cdp.send('Runtime.enable', {}, sessionId);
    await cdp.send('Page.enable', {}, sessionId);
    await sleep(2500);
    return { targetId, sessionId };
  };
  const evalJs = async (sessionId, expression) => {
    const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sessionId);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.exception?.description || r.exceptionDetails.text };
    return r.result.value;
  };
  const shot = async (sessionId, name) => {
    const r = await cdp.send('Page.captureScreenshot', { format: 'png' }, sessionId);
    mkdirSync(join(ROOT, 'logs'), { recursive: true });
    writeFileSync(join(ROOT, 'logs', name), Buffer.from(r.data, 'base64'));
  };

  /* ---------- 弹窗页 ---------- */
  const pop = await openPage('popup.html');
  const popText = await evalJs(pop.sessionId, `document.body.innerText.replace(/\\n+/g,' · ')`);
  ok('弹窗页能打开', typeof popText === 'string' && popText.length > 20, String(popText).slice(0, 110));
  ok('弹窗显示本机服务在线', /在线/.test(popText || ''), '');
  ok('弹窗显示词库数量', /770,?611/.test(String(popText).replace(/\u00a0/g, ' ')), '');
  ok('弹窗显示 AI 模型名', /qwen2\.5:7b/.test(popText || ''), '');
  ok('弹窗显示当前网站', await evalJs(pop.sessionId, `(document.getElementById('siteHost').textContent||'').length > 0`), '');
  const swState = await evalJs(pop.sessionId, `(()=>{
    const s=document.getElementById('siteSwitch');
    return { exists: !!s, on: s && s.classList.contains('on'), modeAll: document.getElementById('modeAll').classList.contains('active'), disabled: s && s.disabled };
  })()`);
  ok('本站开关默认打开', swState && swState.on === true, JSON.stringify(swState));
  ok('默认模式为「所有网站」', swState && swState.modeAll === true, '');

  // 点一下开关，看是否变成关
  await evalJs(pop.sessionId, `document.getElementById('siteSwitch').click(); 'clicked'`);
  await sleep(1200);
  const afterToggle = await evalJs(pop.sessionId, `(()=>{
    const s=document.getElementById('siteSwitch');
    return { on: s.classList.contains('on') };
  })()`);
  ok('点击开关能切换状态', afterToggle && afterToggle.on === false, JSON.stringify(afterToggle));

  /* ---------- 弹窗里的 Anki 面板 ---------- */
  const ankiPanel = await evalJs(pop.sessionId, `(()=>{
    const g = id => (document.getElementById(id)||{}).textContent || '';
    return {state: g('ankiState').trim(), deck: g('ankiDeck').trim(), cards: g('ankiCards').trim(), tip: g('ankiTip').trim(),
            hasSync: !!document.getElementById('ankiSync'), hasFolder: !!document.getElementById('openAnkiFolder')};
  })()`);
  ok('弹窗有 Anki 面板', ankiPanel && ankiPanel.hasSync && ankiPanel.hasFolder, JSON.stringify(ankiPanel).slice(0, 120));
  ok('Anki 连接状态已显示', /已连接|未连接|已关闭|服务未启动/.test(ankiPanel.state), ankiPanel.state);
  ok('显示牌组名', /EdgeEnglish/.test(ankiPanel.deck), ankiPanel.deck);
  ok('显示卡片进度', /张|没有卡片/.test(ankiPanel.cards), ankiPanel.cards);
  await shot(pop.sessionId, 'ui-popup.png');
  await cdp.send('Target.closeTarget', { targetId: pop.targetId });

  /* ---------- 设置页 ---------- */
  const opt = await openPage('options.html');
  const optText = await evalJs(opt.sessionId, `document.body.innerText.replace(/\\n+/g,' · ')`);
  ok('设置页能打开', typeof optText === 'string' && optText.length > 50, String(optText).slice(0, 110));
  ok('设置页显示词库就绪', /770,?611/.test(String(optText).replace(/\u00a0/g, ' ')), '');
  ok('设置页显示生词本路径', /词汇本\.xlsx/.test(optText || ''), '');
  const toggles = await evalJs(opt.sessionId, `(()=>{
    const g = id => document.getElementById(id);
    return {enabled: g('swEnabled').classList.contains('on'), ai: g('swAi').classList.contains('on'), speak: g('swSpeak').classList.contains('on')};
  })()`);
  ok('设置页开关渲染正确', toggles && toggles.enabled === true && toggles.ai === true && toggles.speak === false, JSON.stringify(toggles));

  /* ---------- 设置页的 Anki 区块 ---------- */
  const ankiOpt = await evalJs(opt.sessionId, `(()=>{
    const g = id => document.getElementById(id);
    const sel = g('selVoice');
    return {
      hasSw: !!g('swAnki'), swOn: g('swAnki') && g('swAnki').classList.contains('on'),
      connect: (g('ankiConnect').textContent||'').trim(),
      deck: g('inpDeck').value, model: g('inpModel').value,
      progress: (g('ankiProgress').textContent||'').trim(),
      voices: sel ? [...sel.options].map(o=>o.value) : [],
      voiceSelected: sel ? sel.value : '',
      buttons: ['btnAnkiTest','btnSaveAnki','btnTryVoice','btnAnkiSync','btnAnkiExport','btnAnkiFolder'].filter(id=>!!g(id)).length,
    };
  })()`);
  ok('设置页有 Anki 区块', ankiOpt && ankiOpt.buttons === 6, `按钮 ${ankiOpt && ankiOpt.buttons}/6`);
  ok('同步开关默认打开', ankiOpt && ankiOpt.swOn === true, String(ankiOpt && ankiOpt.swOn));
  ok('牌组名已填充', /EdgeEnglish/.test(ankiOpt.deck || ''), ankiOpt.deck);
  ok('卡片类型名已填充', /EdgeEnglish/.test(ankiOpt.model || ''), ankiOpt.model);
  ok('发音声音下拉已加载', (ankiOpt.voices || []).length > 0, (ankiOpt.voices || []).join(' / '));
  ok('默认选中英文声音', /Zira|en-US|English/i.test(ankiOpt.voiceSelected || ankiOpt.voices.join(' ')), ankiOpt.voiceSelected);
  ok('设置页显示 Anki 连接状态', /连接|未连接|关闭|未启动/.test(ankiOpt.connect), ankiOpt.connect);
  await shot(opt.sessionId, 'ui-options.png');
  await cdp.send('Target.closeTarget', { targetId: opt.targetId });

  ok('页面无 JS 报错', cdp.consoleErrors.length === 0, cdp.consoleErrors.slice(0, 3).join(' | '));

  const pass = results.filter((r) => r.p).length;
  console.log('\n──────────────────────────────');
  console.log(`通过 ${pass}/${results.length}`);
  if (pass !== results.length) results.filter((r) => !r.p).forEach((r) => console.log('  ✗', r.n, r.d));
  code = pass === results.length ? 0 : 2;
} catch (e) {
  console.log('\n[异常]', e.message);
  code = 1;
} finally {
  try { await cdp?.send('Browser.close'); } catch {}
  try { edge.kill(); } catch {}
  await sleep(600);
  try { rmSync(PROFILE, { recursive: true, force: true, maxRetries: 3 }); } catch {}
  process.exit(code);
}

/* 设置页逻辑 */
const $ = (id) => document.getElementById(id);

let settings = null;

async function loadSettings() {
  const res = await chrome.runtime.sendMessage({ type: 'getSettings' });
  settings = (res && res.settings) || {};
  paint();
}

function paint() {
  $('swEnabled').classList.toggle('on', !!settings.enabled);
  $('swAi').classList.toggle('on', settings.showAiButton !== false);
  $('swSpeak').classList.toggle('on', !!settings.autoSpeak);
  const white = settings.mode === 'whitelist';
  $('btnModeAll').className = white ? '' : 'primary';
  $('btnModeWhite').className = white ? 'primary' : '';

  $('listDesc').textContent = white
    ? '当前是「仅指定网站」模式：只有下面这些网站会运行插件。'
    : '当前是「所有网站」模式：下面这些网站会被排除、不运行插件。';

  const list = white ? (settings.allowedHosts || []) : (settings.blockedHosts || []);
  const box = $('hostTags');
  box.textContent = '';
  if (!list.length) {
    const e = document.createElement('span');
    e.className = 'hint';
    e.style.margin = '0';
    e.textContent = white ? '还没有添加任何网站（现在等于哪儿都不运行）' : '还没有排除任何网站';
    box.appendChild(e);
    return;
  }
  list.forEach((h) => {
    const t = document.createElement('span');
    t.className = 'tag';
    t.appendChild(document.createTextNode(h));
    const x = document.createElement('button');
    x.textContent = '✕';
    x.title = '移除';
    x.addEventListener('click', () => removeHost(h));
    t.appendChild(x);
    box.appendChild(t);
  });
}

async function patch(p) {
  const res = await chrome.runtime.sendMessage({ type: 'setSettings', patch: p });
  if (res && res.ok) settings = res.settings;
  paint();
}

function removeHost(host) {
  const key = settings.mode === 'whitelist' ? 'allowedHosts' : 'blockedHosts';
  const list = (settings[key] || []).filter((h) => h !== host);
  patch({ [key]: list });
}

function addHost() {
  const raw = $('newHost').value.trim().toLowerCase();
  if (!raw) return;
  let host = raw;
  try {
    if (host.includes('://')) host = new URL(host).hostname;
  } catch (_) { /* 当纯域名处理 */ }
  host = host.replace(/^www\./, '').replace(/\/.*$/, '');
  if (!host || !/^[a-z0-9.\-]+$/.test(host)) {
    alert('域名格式不对，例如 example.com');
    return;
  }
  const key = settings.mode === 'whitelist' ? 'allowedHosts' : 'blockedHosts';
  const list = new Set(settings[key] || []);
  list.add(host);
  $('newHost').value = '';
  patch({ [key]: [...list] });
}

$('swEnabled').addEventListener('click', () => patch({ enabled: !settings.enabled }));
$('swAi').addEventListener('click', () => patch({ showAiButton: settings.showAiButton === false }));
$('swSpeak').addEventListener('click', () => patch({ autoSpeak: !settings.autoSpeak }));
$('btnModeAll').addEventListener('click', () => patch({ mode: 'all' }));
$('btnModeWhite').addEventListener('click', () => patch({ mode: 'whitelist' }));
$('addHost').addEventListener('click', addHost);
$('newHost').addEventListener('keydown', (e) => { if (e.key === 'Enter') addHost(); });

$('btnXlsx').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'openFile' });
  if (!r || !r.ok) alert((r && r.error) || '打开失败，请确认本地服务在运行。');
});

$('btnFolder').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'openFolder' });
  if (!r || !r.ok) alert((r && r.error) || '打开失败，请确认本地服务在运行。');
});

$('btnWarm').addEventListener('click', async () => {
  const b = $('btnWarm');
  b.disabled = true;
  const old = b.textContent;
  b.textContent = '正在加载模型…（首次可能十几秒）';
  const r = await chrome.runtime.sendMessage({ type: 'warmup' });
  b.disabled = false;
  b.textContent = old;
  alert(r && r.ok ? `模型 ${r.model} 已加载到内存，现在查句子很快。` : ('预热失败：' + ((r && r.error) || '未知原因')));
});

/* ---------------- Anki 卡片设置 ---------------- */

let ankiInfo = null;

async function loadAnki() {
  const st = await chrome.runtime.sendMessage({ type: 'ankiStatus' });
  ankiInfo = st;
  if (!st || !st.ok) {
    $('ankiConnect').innerHTML = '<span class="bad">● 服务未启动</span>';
    $('ankiProgress').textContent = '—';
    return;
  }
  $('swAnki').classList.toggle('on', st.enabled !== false);

  const online = !!st.online;
  $('ankiConnect').innerHTML = online
    ? '<span class="ok">● 已连接 AnkiConnect</span>'
    : (st.enabled === false
      ? '<span class="hint" style="margin:0">同步已关闭</span>'
      : '<span class="bad">● 未连接</span> — 请打开 Anki（并装有 AnkiConnect 插件）');

  const c = st.cards || { total: 0, synced: 0, pending: 0 };
  const busy = (st.queue || 0) + (st.running ? 1 : 0);
  $('ankiProgress').textContent = c.total
    ? `共 ${c.total} 张 · 已同步 ${c.synced} · 待同步 ${c.pending}${busy ? `（处理中 ${busy}）` : ''}`
    : '还没有卡片，去网页上保存一个单词试试';

  if (!$('inpDeck').value) $('inpDeck').value = st.deck || '';
  if (!$('inpModel').value) $('inpModel').value = st.model || '';

  // 声音下拉只加载一次
  const sel = $('selVoice');
  if (!sel.dataset.loaded) {
    const res = await fetchVoices();
    sel.dataset.loaded = '1';
    if (res && res.ok) {
      sel.textContent = '';
      res.voices.forEach((vline) => {
        const [name, culture] = vline.split('|');
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = `${name} (${culture})`;
        sel.appendChild(opt);
      });
      sel.value = st.voice || res.selected || '';
    }
  }
  if (st.voice && sel.value !== st.voice && [...sel.options].some((o) => o.value === st.voice)) {
    sel.value = st.voice;
  }
}

async function fetchVoices() {
  // 通过后台转发到 /anki/voices
  return await chrome.runtime.sendMessage({ type: 'ankiVoices' });
}

async function saveAnkiConfig(patch) {
  const r = await chrome.runtime.sendMessage({ type: 'ankiConfig', patch });
  if (!r || !r.ok) {
    alert((r && r.error) || '保存失败，请确认本地服务在运行。');
    return false;
  }
  await loadAnki();
  return true;
}

$('swAnki').addEventListener('click', async () => {
  const on = !$('swAnki').classList.contains('on');
  await saveAnkiConfig({ enabled: on });
});

$('btnSaveAnki').addEventListener('click', async () => {
  const deck = $('inpDeck').value.trim();
  const model = $('inpModel').value.trim();
  if (!deck || !model) { alert('牌组名和卡片类型名都不能为空'); return; }
  if (await saveAnkiConfig({ deck, model })) {
    $('btnSaveAnki').textContent = '✓ 已保存';
    setTimeout(() => { $('btnSaveAnki').textContent = '保存'; }, 1500);
  }
});

$('selVoice').addEventListener('change', () => {
  saveAnkiConfig({ voice: $('selVoice').value });
});

$('btnTryVoice').addEventListener('click', async () => {
  const b = $('btnTryVoice');
  b.disabled = true;
  const r = await chrome.runtime.sendMessage({ type: 'ankiTryVoice' });
  b.disabled = false;
  if (!r || !r.ok) alert((r && r.error) || '试听失败，请确认本地服务在运行。');
});

$('btnAnkiTest').addEventListener('click', async () => {
  const b = $('btnAnkiTest');
  b.disabled = true;
  b.textContent = '测试中…';
  const r = await chrome.runtime.sendMessage({ type: 'ankiTest' });
  b.disabled = false;
  b.textContent = '测试连接';
  if (r && r.ok) {
    alert(
      'AnkiConnect 连接成功！\n\n' +
      `接口版本：${r.anki_connect_version}\n` +
      `牌组「${$('inpDeck').value}」${r.deck_exists ? '已存在' : '将在首次保存时自动创建'}\n` +
      `卡片类型「${$('inpModel').value}」${r.model_exists ? '已存在' : '将在首次保存时自动创建'}\n\n` +
      `现有牌组：${(r.decks || []).join('、')}`
    );
  } else {
    alert('连接失败：' + ((r && r.error) || '未知原因') +
      '\n\n请确认：1) Anki 已打开  2) 已安装 AnkiConnect 插件（工具→插件→获取插件→2055492159）');
  }
  loadAnki();
});

$('btnAnkiSync').addEventListener('click', async () => {
  const b = $('btnAnkiSync');
  b.disabled = true;
  const old = b.textContent;
  b.textContent = '排队中…';
  const r = await chrome.runtime.sendMessage({ type: 'ankiSync' });
  b.disabled = false;
  b.textContent = old;
  if (r && r.ok) {
    alert(r.queued ? `已把 ${r.queued} 个待同步单词排进队列，稍等几秒回来看进度。` : '没有待同步的卡片，都推过了 ✓');
  } else {
    alert('补同步失败：' + ((r && r.error) || '未知原因'));
  }
  setTimeout(loadAnki, 3000);
});

$('btnAnkiExport').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'ankiExport' });
  if (r && r.ok) {
    alert(`已生成 ${r.rows} 行导入文件：\n${r.file}\n\n在 Anki 里「文件→导入」选它即可（不装 AnkiConnect 也能用）。`);
  } else {
    alert('生成失败：' + ((r && r.error) || '未知原因'));
  }
});

$('btnAnkiFolder').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'openAnkiFolder' });
  if (!r || !r.ok) alert((r && r.error) || '打开失败，请确认本地服务在运行。');
});

async function refreshHealth() {
  const h = await chrome.runtime.sendMessage({ type: 'health' });
  if (h && h.ok) {
    $('svcState').innerHTML = '<span class="ok">● 在线</span>';
    $('dictState').textContent = h.dict_ready
      ? `${h.dict_words.toLocaleString()} 个单词（离线秒查）`
      : '未安装，请运行 tools/build_dict.py';
    $('dictState').className = h.dict_ready ? '' : 'bad';
    $('modelState').textContent = h.ollama_online
      ? `${h.model}（已连接 Ollama${h.model !== h.configured_model ? '，配置的 ' + h.configured_model + ' 不存在已自动替换' : ''}）`
      : 'Ollama 未连接';
    $('modelState').className = h.ollama_online ? '' : 'bad';
    $('xlsxState').textContent = h.xlsx && h.xlsx.exists
      ? `${h.xlsx.rows} 个单词 · ${h.xlsx.path}`
      : `尚未创建 · ${h.xlsx ? h.xlsx.path : ''}`;
  } else {
    $('svcState').innerHTML = '<span class="bad">● 未启动</span> — 请双击项目文件夹里的「启动 EdgeEnglish.bat」';
    $('dictState').textContent = '—';
    $('modelState').textContent = '—';
    $('xlsxState').textContent = '—';
  }
}

loadSettings();
refreshHealth();
loadAnki();
setInterval(() => { refreshHealth(); loadAnki(); }, 10000);

/* 弹窗逻辑 */

const $ = (id) => document.getElementById(id);

function hostOf(url) {
  try {
    const u = new URL(url);
    if (u.protocol === 'file:') return 'file:// 本地文件';
    return u.hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

async function currentTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs && tabs[0];
}

function paintModeMode(settings) {
  const all = $('modeAll');
  const white = $('modeWhite');
  all.classList.toggle('active', settings.mode !== 'whitelist');
  white.classList.toggle('active', settings.mode === 'whitelist');
  $('modeTip').textContent =
    settings.mode === 'whitelist'
      ? `只有你打开开关的网站才运行（当前 ${settings.allowedHosts.length} 个）。`
      : `所有网站默认运行，关掉开关的网站不运行（当前排除 ${settings.blockedHosts.length} 个）。`;
}

async function refresh() {
  const tab = await currentTab();
  const host = hostOf(tab && tab.url);
  $('siteHost').textContent = host || '无法识别当前页面';

  const st = await chrome.runtime.sendMessage({ type: 'siteStatus', url: tab && tab.url });
  if (st && st.ok) {
    paintModeMode(st.settings);
    const sw = $('siteSwitch');
    sw.classList.toggle('on', !!st.enabled);
    sw.disabled = !host || host.startsWith('file://');
    $('siteDot').className = 'dot ' + (st.enabled ? 'on' : 'off');
    $('siteDot').title = st.enabled ? '本站已启用' : '本站已停用';
  }

  const h = await chrome.runtime.sendMessage({ type: 'health' });
  if (h && h.ok) {
    $('offlineWarn').style.display = 'none';
    $('svc').textContent = '在线';
    $('svc').style.color = '#16a34a';
    $('dict').textContent = h.dict_ready ? h.dict_words.toLocaleString() + ' 词' : '未安装';
    $('dict').style.color = h.dict_ready ? '' : '#ef4444';
    $('model').textContent = h.ollama_online ? h.model : 'Ollama 未连接';
    $('model').style.color = h.ollama_online ? '' : '#ef4444';
    $('vocab').textContent = h.xlsx && h.xlsx.rows ? h.xlsx.rows + ' 个单词' : '还没保存过';
  } else {
    $('offlineWarn').style.display = 'block';
    $('svc').textContent = '离线';
    $('svc').style.color = '#ef4444';
  }
}

$('siteSwitch').addEventListener('click', async () => {
  const tab = await currentTab();
  const res = await chrome.runtime.sendMessage({ type: 'toggleSite', url: tab && tab.url });
  if (res && res.ok) {
    $('siteSwitch').classList.toggle('on', !!res.enabled);
    $('siteDot').className = 'dot ' + (res.enabled ? 'on' : 'off');
    paintModeMode(res.settings);
    // 内容脚本监听了 storage 变化，会自己即时生效，无需刷新页面
    if (tab && tab.id) {
      chrome.tabs.sendMessage(tab.id, { type: 'settingsChanged' }, () => void chrome.runtime.lastError);
    }
  }
});

$('modeAll').addEventListener('click', async () => {
  await chrome.runtime.sendMessage({ type: 'setSettings', patch: { mode: 'all' } });
  refresh();
});

$('modeWhite').addEventListener('click', async () => {
  await chrome.runtime.sendMessage({ type: 'setSettings', patch: { mode: 'whitelist' } });
  refresh();
});

$('openVocab').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'openFile' });
  if (!r || !r.ok) {
    alert((r && r.error) || '打开失败，请检查本地服务是否启动。');
  }
});

$('openOptions').addEventListener('click', () => {
  chrome.runtime.openOptionsPage();
});

/* ---------------- Anki 面板 ---------------- */

async function refreshAnki() {
  const st = await chrome.runtime.sendMessage({ type: 'ankiStatus' });
  const dot = $('ankiDot');
  if (!st || !st.ok) {
    dot.className = 'dot off';
    $('ankiState').textContent = '服务未启动';
    $('ankiState').style.color = '#ef4444';
    $('ankiDeck').textContent = '—';
    $('ankiCards').textContent = '—';
    $('ankiTip').textContent = '先双击「启动 EdgeEnglish.bat」，再重开这个弹窗。';
    return;
  }
  const online = !!st.online;
  const enabled = st.enabled !== false;
  dot.className = 'dot ' + (enabled && online ? 'on' : (enabled ? '' : 'off'));
  $('ankiState').textContent = !enabled ? '已关闭同步' : (online ? '已连接' : '未连接');
  $('ankiState').style.color = !enabled ? '#98a2b3' : (online ? '#16a34a' : '#f59e0b');
  $('ankiDeck').textContent = st.deck || '—';

  const c = st.cards || { total: 0, synced: 0, pending: 0 };
  $('ankiCards').textContent = c.total
    ? `${c.total} 张 · 已同步 ${c.synced} · 待同步 ${c.pending}`
    : '还没有卡片';

  const busy = (st.queue || 0) + (st.running ? 1 : 0);
  let tip = '';
  if (busy > 0) {
    tip = `正在处理${st.running ? '「' + st.running + '」等 ' : ' '}${busy} 个单词…`;
  } else if (!enabled) {
    tip = '同步已关闭，卡片只存在 anki 文件夹里。';
  } else if (!online && c.pending > 0) {
    tip = `Anki 没开：${c.pending} 张卡片已存本地，打开 Anki 后点「一键补同步」。`;
  } else if (!online) {
    tip = '打开 Anki（需 AnkiConnect 插件）后，卡片会自动推进去。';
  } else if (c.pending > 0) {
    tip = `还有 ${c.pending} 张待推送。`;
  } else {
    tip = '全部已同步 ✓';
  }
  if (online && st.last_error) tip += '｜上次错误：' + String(st.last_error).slice(0, 48);
  $('ankiTip').textContent = tip;
}

$('ankiSync').addEventListener('click', async () => {
  const btn = $('ankiSync');
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = '排队中…';
  const r = await chrome.runtime.sendMessage({ type: 'ankiSync' });
  if (r && r.ok) {
    btn.textContent = r.queued ? `已排队 ${r.queued} 个` : '没有待同步的';
  } else {
    btn.textContent = '失败';
    $('ankiTip').textContent = (r && r.error) || '补同步失败';
  }
  setTimeout(() => { btn.textContent = old; btn.disabled = false; refreshAnki(); }, 1800);
  // 后台处理要时间，稍后再刷一次状态
  setTimeout(refreshAnki, 6000);
});

$('openAnkiFolder').addEventListener('click', async () => {
  const r = await chrome.runtime.sendMessage({ type: 'openAnkiFolder' });
  if (!r || !r.ok) alert((r && r.error) || '打开失败，请确认本地服务在运行。');
});

refresh();
refreshAnki();

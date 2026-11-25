/**
 * EdgeEnglish 后台脚本（Service Worker）
 * 职责：
 *   1. 代所有页面去请求本地服务 127.0.0.1:8766（绕过网页 CORS 限制）
 *   2. 站点开关的判断与存储
 *   3. 右键菜单「解释选中的英文」
 *   4. Anki 卡片状态查询 / 一键补同步
 */

const API = 'http://127.0.0.1:8766';   // 8765 让给 AnkiConnect，不要改

const DEFAULT_SETTINGS = {
  enabled: true,        // 总开关
  mode: 'all',          // 'all' = 所有网站启用；'whitelist' = 仅白名单网站
  blockedHosts: [],     // 黑名单模式：这些网站不启用
  allowedHosts: [],     // 白名单模式：只有这些网站启用
  showAiButton: true,   // 悬浮框里是否显示「AI 详解」按钮
  autoSpeak: false      // 查词时是否自动发音
};

/* ---------------- 设置读写 ---------------- */

async function getSettings() {
  const got = await chrome.storage.local.get('settings');
  return Object.assign({}, DEFAULT_SETTINGS, got.settings || {});
}

async function setSettings(patch) {
  const next = Object.assign(await getSettings(), patch);
  await chrome.storage.local.set({ settings: next });
  return next;
}

function hostOf(url) {
  try {
    const u = new URL(url);
    if (u.protocol === 'file:') return 'file';
    return u.hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

/** 一个网址是否启用插件 */
function isEnabledFor(settings, host) {
  if (!settings.enabled) return false;
  if (!host) return true;
  if (settings.mode === 'whitelist') {
    return settings.allowedHosts.some((h) => host === h || host.endsWith('.' + h));
  }
  return !settings.blockedHosts.some((h) => host === h || host.endsWith('.' + h));
}

/* ---------------- 请求本地服务 ---------------- */

async function callServer(path, options = {}) {
  const url = API + path;
  const init = {
    method: options.method || 'GET',
    headers: { 'Content-Type': 'application/json' }
  };
  if (options.body) init.body = JSON.stringify(options.body);
  try {
    const res = await fetch(url, init);
    const data = await res.json();
    return data;
  } catch (e) {
    return {
      ok: false,
      offline: true,
      error: '本地服务没有启动。请双击项目文件夹里的「启动 EdgeEnglish.bat」。'
    };
  }
}

/* ---------------- 消息路由 ---------------- */

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    try {
      switch (msg && msg.type) {
        case 'siteStatus': {
          const settings = await getSettings();
          const host = hostOf(msg.url || (sender.tab && sender.tab.url) || '');
          sendResponse({
            ok: true,
            enabled: isEnabledFor(settings, host),
            host,
            settings
          });
          return;
        }
        case 'getSettings': {
          sendResponse({ ok: true, settings: await getSettings() });
          return;
        }
        case 'setSettings': {
          sendResponse({ ok: true, settings: await setSettings(msg.patch || {}) });
          return;
        }
        case 'toggleSite': {
          const settings = await getSettings();
          const host = msg.host || hostOf(msg.url || '');
          if (!host) {
            sendResponse({ ok: false, error: '拿不到当前网站地址' });
            return;
          }
          let next;
          if (settings.mode === 'whitelist') {
            const list = new Set(settings.allowedHosts);
            list.has(host) ? list.delete(host) : list.add(host);
            next = await setSettings({ allowedHosts: [...list] });
          } else {
            const list = new Set(settings.blockedHosts);
            list.has(host) ? list.delete(host) : list.add(host);
            next = await setSettings({ blockedHosts: [...list] });
          }
          sendResponse({
            ok: true,
            settings: next,
            enabled: isEnabledFor(next, host),
            host
          });
          return;
        }
        case 'health': {
          sendResponse(await callServer('/health'));
          return;
        }
        case 'word': {
          const q = encodeURIComponent(msg.word || '');
          const ctx = encodeURIComponent(msg.context || '');
          sendResponse(await callServer(`/word?q=${q}&context=${ctx}`));
          return;
        }
        case 'explain': {
          sendResponse(
            await callServer('/explain', {
              method: 'POST',
              body: { text: msg.text, context: msg.context || '', mode: msg.mode || 'sentence' }
            })
          );
          return;
        }
        case 'save': {
          sendResponse(await callServer('/save', { method: 'POST', body: msg.payload || {} }));
          return;
        }
        case 'openFile': {
          sendResponse(await callServer('/open-file'));
          return;
        }
        case 'openFolder': {
          sendResponse(await callServer('/open-folder'));
          return;
        }
        case 'warmup': {
          sendResponse(await callServer('/warmup', { method: 'POST', body: {} }));
          return;
        }
        /* ---------- Anki ---------- */
        case 'ankiStatus': {
          sendResponse(await callServer('/anki/status'));
          return;
        }
        case 'ankiTest': {
          sendResponse(await callServer('/anki/test'));
          return;
        }
        case 'ankiSync': {
          sendResponse(await callServer('/anki/sync', { method: 'POST', body: {} }));
          return;
        }
        case 'ankiExport': {
          sendResponse(await callServer('/anki/export'));
          return;
        }
        case 'openAnkiFolder': {
          sendResponse(await callServer('/open-anki-folder'));
          return;
        }
        case 'openAnkiExport': {
          sendResponse(await callServer('/open-anki-export'));
          return;
        }
        case 'ankiProcess': {
          sendResponse(await callServer('/anki/process', {
            method: 'POST',
            body: { word: msg.word, ai: msg.ai !== false }
          }));
          return;
        }
        case 'ankiVoices': {
          sendResponse(await callServer('/anki/voices'));
          return;
        }
        case 'ankiConfig': {
          sendResponse(await callServer('/anki/config', { method: 'POST', body: msg.patch || {} }));
          return;
        }
        case 'ankiTryVoice': {
          sendResponse(await callServer('/anki/try-voice', { method: 'POST', body: {} }));
          return;
        }
        default:
          sendResponse({ ok: false, error: 'unknown message: ' + (msg && msg.type) });
      }
    } catch (e) {
      sendResponse({ ok: false, error: String((e && e.message) || e) });
    }
  })();
  return true; // 异步响应
});

/* ---------------- 右键菜单 ---------------- */

function buildMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: 'ee-explain',
      title: '用 EdgeEnglish 解释选中的英文',
      contexts: ['selection']
    });
  });
}

chrome.runtime.onInstalled.addListener(buildMenus);
chrome.runtime.onStartup.addListener(buildMenus);

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== 'ee-explain') return;
  const text = (info.selectionText || '').trim();
  if (!text) return;
  chrome.tabs.sendMessage(tab.id, { type: 'explainSelection', text }, () => void chrome.runtime.lastError);
});

/* ---------------- 首次安装给出引导 ---------------- */
chrome.runtime.onInstalled.addListener(async (details) => {
  if (details.reason !== 'install') return;
  const got = await chrome.storage.local.get('settings');
  if (!got.settings) await chrome.storage.local.set({ settings: DEFAULT_SETTINGS });
});

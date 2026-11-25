// 端到端冒烟测试：直接打本地服务的接口，验证查词/变形/句子/AI/Excel 保存
const API = 'http://127.0.0.1:8766';

const results = [];
function ok(name, pass, detail) {
  results.push({ name, pass, detail });
  console.log(`${pass ? 'PASS' : 'FAIL'}  ${name}  ${detail ?? ''}`);
}

async function j(path, init) {
  const r = await fetch(API + path, init);
  return r.json();
}

const post = (path, body) => j(path, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

const t0 = Date.now();
const health = await j('/health').catch(() => null);
ok('服务在线 /health', !!health && health.ok === true, health ? `词库 ${health.dict_words} 词 · 模型 ${health.model}` : '连不上');
if (!health) process.exit(1);

// 1. 基础查词
const apple = await j('/word?q=apple');
ok('查词 apple', apple.ok && apple.found, apple.found ? apple.entry.translation[0] : JSON.stringify(apple).slice(0, 120));

// 2. 大小写/标点容错
const cap = await j('/word?q=' + encodeURIComponent('Apples,'));
ok('容错 "Apples,"', cap.ok && cap.found && /apple/i.test(cap.entry.word), cap.entry ? cap.entry.word : '');
if (cap.entry && cap.entry.matched_form) console.log('      → 变形命中:', cap.entry.matched_form, '→', cap.entry.word);

// 3. 变形还原（时态）
for (const w of ['went', 'running', 'children']) {
  const r = await j('/word?q=' + w);
  const base = r.entry ? (r.entry.matched_form ? r.entry.word : r.entry.word) : null;
  ok(`变形 ${w}`, r.ok && (r.found || !!r.ai), r.entry ? `→ ${r.entry.word}${r.entry.matched_form ? ' (via lemma)' : ''}` : '走 AI');
}

// 4. 生僻词 → AI 兜底
const weird = await j('/word?q=' + encodeURIComponent('sesquipedalian'));
ok('生僻词兜底', weird.ok && (weird.found || !!weird.ai), weird.found ? '词库直接命中' : (weird.ai ? 'AI 兜底成功' : JSON.stringify(weird).slice(0, 120)));

// 5. 句子解释
const t1 = Date.now();
const sent = await post('/explain', {
  text: 'The committee has decided to postpone the meeting until further notice.',
  mode: 'sentence',
});
ok('句子解释', sent.ok && (sent.translation || sent.raw),
  sent.ok ? `${((Date.now() - t1) / 1000).toFixed(1)}s · ${(sent.translation || sent.raw || '').slice(0, 60)}` : JSON.stringify(sent).slice(0, 150));

// 6. 单词 AI 讲解
const aiWord = await post('/explain', { text: 'serendipity', mode: 'word' });
ok('单词 AI 讲解', aiWord.ok && (aiWord.meanings?.length || aiWord.raw),
  aiWord.ok ? ((aiWord.meanings || []).map((m) => `${m.pos} ${m.meaning}`).join('; ') || String(aiWord.raw).slice(0, 60)) : '');

// 7. 保存到 Excel（两次，验证去重累加）
const payload = {
  word: 'apple',
  phonetic: '/ˈæpl/',
  meaning: 'n. 苹果',
  context: 'An apple a day keeps the doctor away.',
  site: 'smoketest.local',
  title: '冒烟测试页面',
};
const s1 = await post('/save', payload);
ok('保存到 Excel', s1.ok, s1.ok ? `第 ${s1.row} 行 · ${s1.file}` : s1.error);
const s2 = await post('/save', payload);
ok('重复保存去重', s2.ok && s2.is_new === false, s2.ok ? `同一行 ${s2.row}，总数 ${s2.total}` : s2.error);

// 8. 词库规模
ok('词库规模', health.dict_words > 500000, `${health.dict_words.toLocaleString()} 词`);

console.log('\n──────────────────────────────');
const pass = results.filter((r) => r.pass).length;
console.log(`通过 ${pass}/${results.length}  总耗时 ${((Date.now() - t0) / 1000).toFixed(1)}s`);
process.exit(pass === results.length ? 0 : 2);

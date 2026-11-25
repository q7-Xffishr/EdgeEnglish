// 变形还原 / 边界词抽查
const words = ['went', 'brightest', 'spokesmen', 'unhappier', "don't", 'China', 'JavaScript', 'well-known', 'apples'];

for (const w of words) {
  const r = await fetch('http://127.0.0.1:8766/word?q=' + encodeURIComponent(w)).then((x) => x.json());
  if (r.found) {
    const e = r.entry;
    const how = e.matched_form ? `lemma(${e.matched_form})` : 'exact';
    console.log(
      (w + '                ').slice(0, 14),
      '→',
      (e.word + '                ').slice(0, 14),
      how.padEnd(18),
      (e.phonetic || '-').padEnd(16),
      (e.translation[0] || '').slice(0, 40)
    );
  } else {
    console.log((w + '                ').slice(0, 14), '→ 未收录，AI 兜底:', !!r.ai);
  }
}

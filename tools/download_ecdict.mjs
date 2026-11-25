// 下载 ECDICT 完整版 CSV（走 ghproxy 镜像），自动重试
import { createWriteStream } from 'node:fs';
import { mkdir, stat, unlink } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = process.argv[2] ?? join(ROOT, 'data', 'ecdict.csv');
const SOURCES = [
  'https://ghproxy.net/https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv',
  'https://gh-proxy.com/https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv',
  'https://ghfast.top/https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv',
];

await mkdir(dirname(OUT), { recursive: true });

for (const url of SOURCES) {
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      console.log(`[try] ${url} (第 ${attempt} 次)`);
      const ac = new AbortController();
      const timer = setTimeout(() => ac.abort(), 120_000);
      const res = await fetch(url, { signal: ac.signal });
      clearTimeout(timer);
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      const total = Number(res.headers.get('content-length') || 0);
      console.log(`[ok] 开始接收，content-length=${total}`);
      await pipeline(Readable.fromWeb(res.body), createWriteStream(OUT));
      const s = await stat(OUT);
      console.log(`[done] ${OUT} = ${(s.size / 1048576).toFixed(1)} MB`);
      process.exit(0);
    } catch (e) {
      console.log(`[fail] ${e.cause?.code ?? e.message}`);
      await unlink(OUT).catch(() => {});
    }
  }
}
console.error('[FATAL] 所有镜像均下载失败');
process.exit(1);

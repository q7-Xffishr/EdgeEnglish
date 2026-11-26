// 把 extension/icons 下的 PNG 打包成 dict.ico（Vista+ 支持 PNG 压缩的 ICO 条目）
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const ICON_DIR = join(ROOT, 'extension', 'icons');
const OUT = join(ICON_DIR, 'dict.ico');

const sizes = [16, 32, 48, 128];
const images = [];
for (const s of sizes) {
  const p = join(ICON_DIR, `icon${s}.png`);
  if (!existsSync(p)) continue;
  images.push({ size: s, data: readFileSync(p) });
}
if (!images.length) {
  console.error('没有找到 icon*.png，先运行 node tools/make_icons.mjs');
  process.exit(1);
}

const HEADER = 6;
const ENTRY = 16;
const header = Buffer.alloc(HEADER);
header.writeUInt16LE(0, 0);          // reserved
header.writeUInt16LE(1, 2);          // type = icon
header.writeUInt16LE(images.length, 4);

const entries = [];
let offset = HEADER + ENTRY * images.length;
for (const img of images) {
  const e = Buffer.alloc(ENTRY);
  e.writeUInt8(img.size >= 256 ? 0 : img.size, 0);   // width
  e.writeUInt8(img.size >= 256 ? 0 : img.size, 1);   // height
  e.writeUInt8(0, 2);                                 // palette
  e.writeUInt8(0, 3);                                 // reserved
  e.writeUInt16LE(1, 4);                              // planes
  e.writeUInt16LE(32, 6);                             // bit count
  e.writeUInt32LE(img.data.length, 8);                // bytes in resource
  e.writeUInt32LE(offset, 12);                        // offset
  entries.push(e);
  offset += img.data.length;
}

writeFileSync(OUT, Buffer.concat([header, ...entries, ...images.map((i) => i.data)]));
console.log(`生成 ${OUT}（${images.length} 个尺寸：${sizes.filter((s) => existsSync(join(ICON_DIR, `icon${s}.png`))).join('/')}，${readFileSync(OUT).length} 字节）`);

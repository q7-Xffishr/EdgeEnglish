// 生成扩展图标：蓝底圆角方块 + 白色字母 E（纯 Node，自写 PNG 编码）
import { deflateSync } from 'node:zlib';
import { writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = process.argv[2] ?? join(ROOT, 'extension', 'icons');
mkdirSync(OUT, { recursive: true });

const CRC_TABLE = (() => {
  const t = new Int32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length, 0);
  const t = Buffer.from(type, 'ascii');
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([t, data])), 0);
  return Buffer.concat([len, t, data, crc]);
}

function encodePNG(width, height, rgba) {
  const sig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;   // bit depth
  ihdr[9] = 6;   // RGBA
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;
  const raw = Buffer.alloc((width * 4 + 1) * height);
  for (let y = 0; y < height; y++) {
    raw[y * (width * 4 + 1)] = 0;
    rgba.copy(raw, y * (width * 4 + 1) + 1, y * width * 4, (y + 1) * width * 4);
  }
  return Buffer.concat([
    sig,
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

/** 画一个尺寸 S 的图标（4 倍超采样抗锯齿） */
function drawIcon(S) {
  const SS = 4;
  const N = S * SS;
  const acc = new Float64Array(N * N * 4); // 累积覆盖率

  const radius = N * 0.235;
  const inRoundRect = (x, y) => {
    const r = radius;
    const cx = Math.min(Math.max(x, r), N - r);
    const cy = Math.min(Math.max(y, r), N - r);
    const dx = x - cx;
    const dy = y - cy;
    return dx * dx + dy * dy <= r * r || (x >= r && x <= N - r) || (y >= r && y <= N - r);
  };

  const inBar = (x, y, x0, y0, x1, y1) => x >= x0 && x <= x1 && y >= y0 && y <= y1;

  // 白色大写 E 的几何形状（相对坐标）
  const u = N;
  const stemX0 = u * 0.315, stemX1 = u * 0.405;
  const topY0 = u * 0.255, topY1 = u * 0.345;
  const midY0 = u * 0.44, midY1 = u * 0.53;
  const botY0 = u * 0.625, botY1 = u * 0.715;
  const armTopX1 = u * 0.685;
  const armMidX1 = u * 0.625;
  const armBotX1 = u * 0.685;

  for (let y = 0; y < N; y++) {
    for (let x = 0; x < N; x++) {
      const px = x + 0.5;
      const py = y + 0.5;
      if (!inRoundRect(px, py)) continue;

      // 背景：竖向渐变蓝
      const t = py / N;
      const r = Math.round(59 + (30 - 59) * t);
      const g = Math.round(130 + (64 - 130) * t);
      const b = Math.round(246 + (175 - 246) * t);

      const isE =
        inBar(px, py, stemX0, topY0, armTopX1, topY1) ||      // 上横
        inBar(px, py, stemX0, midY0, armMidX1, midY1) ||      // 中横
        inBar(px, py, stemX0, botY0, armBotX1, botY1) ||      // 下横
        inBar(px, py, stemX0, topY0, stemX1, botY1);          // 竖

      const i = (y * N + x) * 4;
      if (isE) {
        acc[i] = 255; acc[i + 1] = 255; acc[i + 2] = 255; acc[i + 3] = 255;
      } else {
        acc[i] = r; acc[i + 1] = g; acc[i + 2] = b; acc[i + 3] = 255;
      }
    }
  }

  // 下采样
  const out = Buffer.alloc(S * S * 4);
  for (let y = 0; y < S; y++) {
    for (let x = 0; x < S; x++) {
      let r = 0, g = 0, b = 0, a = 0, n = 0;
      for (let sy = 0; sy < SS; sy++) {
        for (let sx = 0; sx < SS; sx++) {
          const i = ((y * SS + sy) * N + (x * SS + sx)) * 4;
          r += acc[i]; g += acc[i + 1]; b += acc[i + 2]; a += acc[i + 3]; n++;
        }
      }
      const o = (y * S + x) * 4;
      out[o] = Math.round(r / n);
      out[o + 1] = Math.round(g / n);
      out[o + 2] = Math.round(b / n);
      out[o + 3] = Math.round(a / n);
    }
  }
  return encodePNG(S, S, out);
}

for (const size of [16, 32, 48, 128]) {
  const p = join(OUT, `icon${size}.png`);
  writeFileSync(p, drawIcon(size));
  console.log('生成', p);
}
console.log('图标完成');

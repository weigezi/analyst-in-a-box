/**
 * Render architecture HTML to PNG with Chrome.
 * Requires: python3 arch_full.py  (writes /tmp/arch_full_build/*.html)
 *
 *   node render_arch_full.mjs
 */
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import fs from 'node:fs';

const diag = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(diag, '..', '..', 'tools', 'browser-check', 'check.mjs'));
const { chromium } = require('playwright-core');

const assets = path.join(diag, '..', 'assets');
const htmlDir = process.env.ARCH_HTML_DIR || '/tmp/arch_full_build';
const chromePath = process.env.CHROME_PATH || '/usr/bin/google-chrome';

const jobs = [];
for (const lang of ['zh', 'en']) {
  jobs.push({ html: `arch_full.${lang}.html`, png: `arch_full.${lang}.png`, width: 1280, scale: 1.5 });
  for (const part of ['intake', 'steps', 'loops', 'plan']) {
    jobs.push({ html: `arch_full.${part}.${lang}.html`, png: `arch_full.${part}.${lang}.png`, width: 460, scale: 2 });
  }
}

const browser = await chromium.launch({
  executablePath: chromePath,
  args: ['--no-sandbox', '--disable-gpu', '--font-render-hinting=none'],
});

for (const job of jobs) {
  const src = path.join(htmlDir, job.html);
  if (!fs.existsSync(src)) throw new Error(`missing ${src}; run python3 arch_full.py first`);
  const dest = path.join(assets, job.png);
  const page = await browser.newPage({
    viewport: { width: job.width, height: 900 },
    deviceScaleFactor: job.scale,
  });
  await page.goto(pathToFileURL(src).href, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts && document.fonts.ready);
  await page.waitForTimeout(150);
  const box = await page.evaluate(() => {
    const el = document.querySelector('main.page');
    const r = el.getBoundingClientRect();
    return { w: Math.ceil(r.width), h: Math.ceil(el.scrollHeight) };
  });
  await page.setViewportSize({ width: job.width, height: Math.max(box.h, 100) });
  await page.screenshot({ path: dest, fullPage: true, type: 'png' });
  const h = box.h;
  const st = fs.statSync(dest);
  console.log(job.png, 'cssH', h, 'bytes', st.size);
  await page.close();
}

await browser.close();

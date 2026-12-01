#!/usr/bin/env node
/**
 * Element-targeted screenshots for README assets.
 * Run after `uv run --frozen python site/build.py`:
 *   node docs/assets/shot_png.mjs
 *
 * Uses playwright-core from tools/browser-check (not a skill dependency).
 */
import { createRequire } from "node:module";
import { existsSync, mkdirSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../..");
const dist = path.join(root, "site/dist");
const out = here;
const require = createRequire(path.join(root, "tools/browser-check/package.json"));
const { chromium } = require("playwright-core");
const CHROME =
  process.env.CHROME ||
  ["/opt/google/chrome/chrome", "/usr/bin/google-chrome-stable", "/usr/bin/google-chrome", "/usr/bin/chromium"].find(existsSync);
if (!CHROME) {
  console.error("no Chrome/Chromium found; set CHROME=");
  process.exit(1);
}
if (!existsSync(path.join(dist, "index.html"))) {
  console.error("site/dist missing; run uv run --frozen python site/build.py first");
  process.exit(1);
}

const file = (rel) => pathToFileURL(path.join(dist, rel)).href;

async function shot(page, selector, dest, { pad = 8, full = false } = {}) {
  const loc = page.locator(selector).first();
  await loc.waitFor({ state: "visible", timeout: 15000 });
  if (full) {
    await page.screenshot({ path: dest, fullPage: true });
  } else {
    await loc.screenshot({ path: dest });
  }
  console.log("png:", dest);
}

const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 1100 }, deviceScaleFactor: 1 });

// session: home session / stepper box
for (const [rel, dest] of [
  ["index.html", "session.zh.png"],
  ["en/index.html", "session.en.png"],
]) {
  const page = await ctx.newPage();
  await page.goto(file(rel));
  await page.evaluate(() => document.fonts.ready);
  const sel = (await page.locator("#stepper").count()) ? "#stepper" : ".session, .hero-card, .chat, main .wrap";
  await shot(page, sel, path.join(out, dest));
  await page.close();
}

// split: breakdown tree on the revenue report
for (const [rel, dest] of [
  ["reports/revenue_last_week.html", "split.zh.png"],
  ["en/reports/revenue_last_week.html", "split.en.png"],
]) {
  const page = await ctx.newPage();
  await page.goto(file(rel));
  await page.evaluate(() => document.fonts.ready);
  const sel = (await page.locator("#s-tree .tree-fig").count())
    ? "#s-tree .tree-fig"
    : (await page.locator("#s-tree .tree").count())
      ? "#s-tree .tree"
      : "#s-tree";
  await shot(page, sel, path.join(out, dest));
  await page.close();
}

// world: graph page canvas
for (const [rel, dest] of [
  ["graph.html", "world.zh.png"],
  ["en/graph.html", "world.en.png"],
]) {
  const page = await ctx.newPage();
  await page.goto(file(rel));
  await page.evaluate(() => document.fonts.ready);
  const sel = (await page.locator(".gm-canvas, #view-tree, .graph").count()) ? ".gm-canvas, #view-tree, main" : "main";
  await shot(page, sel.split(",")[0].trim(), path.join(out, dest));
  await page.close();
}

// learn: before → after comparison (0/1 → 1/1 bars live in #lr-compare)
for (const [rel, dest, home] of [
  ["learning.html", "learn.zh.png", "index.html"],
  ["en/learning.html", "learn.en.png", "en/index.html"],
]) {
  const page = await ctx.newPage();
  if (existsSync(path.join(dist, rel))) {
    await page.goto(file(rel));
    await page.evaluate(() => document.fonts.ready);
    if (await page.locator("#lr-compare").count()) {
      await shot(page, "#lr-compare", path.join(out, dest));
      await page.close();
      continue;
    }
    if (await page.locator(".lr-three, .lr-share").count()) {
      await shot(page, ".lr-three", path.join(out, dest));
      await page.close();
      continue;
    }
  }
  await page.goto(file(home));
  await page.evaluate(() => document.fonts.ready);
  await shot(page, "#m-learn", path.join(out, dest));
  await page.close();
}

// case HTML report tabs — prefer public.case (may be quiet); use revenue_last_week.case for richer sum
async function caseShot(rel, tab, dest) {
  const page = await ctx.newPage();
  await page.goto(file(rel));
  await page.evaluate(() => document.fonts.ready);
  // Switch tab via the same JS the page ships
  await page.evaluate((t) => {
    const b = document.querySelector(`nav.tabs button[data-t="${t}"]`);
    if (b) b.click();
    else if (typeof go === "function") go(t);
  }, tab);
  await page.waitForTimeout(300);
  // Clip the active panel (avoids sticky header eating the top)
  const panel = tab === "struct" ? "#t-struct" : "#t-sum";
  if (tab === "struct") {
    // Let the knowledge-graph iframe paint before the shot.
    const frame = page.frameLocator("iframe.network-embed.kg, iframe.network-embed").first();
    try {
      await frame.locator("body").waitFor({ state: "attached", timeout: 8000 });
      await page.waitForTimeout(500);
    } catch {
      /* graph optional for the workspace crop */
    }
  }
  await shot(page, panel, path.join(out, dest));
  await page.close();
}

// report.*.png: prefer public.case — it is period-over-period so R1/R2 clues show in「三句话」.
// workspace.*.png: demo-shop revenue case has a fuller structure layer.
const reportZh = existsSync(path.join(dist, "reports/public.case.html"))
  ? "reports/public.case.html"
  : "reports/revenue_last_week.case.html";
const reportEn = existsSync(path.join(dist, "en/reports/public.case.html"))
  ? "en/reports/public.case.html"
  : "en/reports/revenue_last_week.case.html";
const structZh = existsSync(path.join(dist, "reports/revenue_last_week.case.html"))
  ? "reports/revenue_last_week.case.html"
  : reportZh;
const structEn = existsSync(path.join(dist, "en/reports/revenue_last_week.case.html"))
  ? "en/reports/revenue_last_week.case.html"
  : reportEn;

await caseShot(reportZh, "sum", "report.zh.png");
await caseShot(reportEn, "sum", "report.en.png");
await caseShot(structZh, "struct", "workspace.zh.png");
await caseShot(structEn, "struct", "workspace.en.png");

await browser.close();
console.log("done →", out);

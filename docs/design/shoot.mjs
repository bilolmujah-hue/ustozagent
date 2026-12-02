// Dizayn konsepsiyalari skrinshotlari: 3 konsepsiya × holatlar × 2560/1440/390.
//   python -m http.server 8765        (repo ildizida)
//   npm i playwright-core && node docs/design/shoot.mjs http://127.0.0.1:8765 [a,b,c]
// Natija: docs/design/shots/<konsepsiya>-<holat>-<kenglik>.png. Kompyuterda o'rnatilgan Chrome ishlatiladi.
import { chromium } from "playwright-core";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const BASE = process.argv[2] || "http://127.0.0.1:8765";
const ONLY = (process.argv[3] || "a,b,c").split(",");
const OUT = process.env.OUT || join(dirname(fileURLToPath(import.meta.url)), "shots");
mkdirSync(OUT, { recursive: true });
const CONCEPTS = {
  a: { file: "a-command-center.html", states: ["idle", "lesson", "select", "share"] },
  b: { file: "b-spotlight.html", states: ["idle", "lesson", "select", "share", "cmdk"] },
  c: { file: "c-sinf-xaritasi.html", states: ["idle", "lesson", "select", "share"], main: "light" },
};
const SIZES = [
  { w: 2560, h: 1440, dsf: 1 },
  { w: 1440, h: 900, dsf: 1 },
  { w: 390, h: 844, dsf: 2, mobile: true },
];
const browser = await chromium.launch({ channel: "chrome" });
for (const key of ONLY) {
  const c = CONCEPTS[key];
  for (const size of SIZES) {
    const ctx = await browser.newContext({ viewport: { width: size.w, height: size.h }, deviceScaleFactor: size.dsf,
      isMobile: !!size.mobile, hasTouch: !!size.mobile });
    const page = await ctx.newPage();
    for (const st of c.states) {
      const main = c.main || "dark", other = main === "dark" ? "light" : "dark";
      for (const theme of size.w === 1440 ? [main, other] : [main]) {
        await page.goto(`${BASE}/docs/design/${c.file}?s=${st}&theme=${theme}`);
        await page.evaluate(() => document.fonts.ready);
        await page.waitForTimeout(450);  // kirish animatsiyalari tugasin
        const name = `${key}-${st}-${size.w}${theme !== main ? "-" + theme : ""}.png`;
        await page.screenshot({ path: join(OUT, name) });
        console.log(name);
      }
    }
    await ctx.close();
  }
}
await browser.close();

/**
 * Real-browser verification of the Track Changes overlap / adjacency fix.
 *
 * Opens /tc_verify_harness.html served by Vite, waits for the harness to
 * run its scenarios against a live TipTap editor + the LIVE TrackChanges
 * extension, and reports PASS / FAIL + a screenshot. Exits non-zero on
 * any scenario failure.
 */
import { chromium } from "playwright";

const BASE = process.env.CMS_BASE_URL || "http://localhost:5173";

interface Result {
  name: string;
  pass: boolean;
  want: string;
  got: string;
  html: string;
  forbidHit: string[];
}

async function run() {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await ctx.newPage();
  page.on("pageerror", (err) => console.log("[browser pageerror]", err.message));
  page.on("console", (m) => {
    if (m.type() === "error") console.log("[browser error]", m.text());
  });

  await page.goto(`${BASE}/tc_verify_harness.html`, { waitUntil: "load" });
  // Harness runs synchronously on module load; just wait for the summary.
  await page.waitForSelector("#summary", { timeout: 60000 });
  const results = await page.evaluate(
    () => (window as any).__tcVerifyResults__ as Result[],
  );
  for (const r of results) {
    console.log(
      `${r.pass ? "PASS" : "FAIL"}  ${r.name}\n    want: ${JSON.stringify(r.want)}\n    got:  ${JSON.stringify(r.got)}\n    html: ${r.html}`,
    );
    if (r.forbidHit.length) console.log(`    forbidden found: ${r.forbidHit.join(", ")}`);
  }
  await page.screenshot({ path: "/tmp/tc_overlap_verify.png", fullPage: true });
  const failed = results.filter((r) => !r.pass);
  console.log(
    `\n${failed.length === 0 ? `ALL PASSED ✓ (${results.length} scenarios)` : `FAILED: ${failed.length}/${results.length}`}`,
  );
  await browser.close();
  process.exit(failed.length === 0 ? 0 : 1);
}

run().catch((err) => {
  console.error("verify_tc_overlap crashed:", err);
  process.exit(2);
});

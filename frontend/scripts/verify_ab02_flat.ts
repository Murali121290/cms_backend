/**
 * End-to-end verification of the AB02 flat-card First-Occurrence
 * Reference highlight fix.
 *
 * File 540 (Jensen ch027) has exactly one AB02 BP finding — a
 * SINGLETON — so it renders as a FLAT card, not a grouped card.
 * The flat card's reference row (``[data-testid="flat-ab-reference"]``)
 * was the buggy path: the click handler used to omit ``endOffset``,
 * dispatching ``null`` into the referenceHighlightKey plugin and
 * clearing the amber highlight.
 *
 * This script clicks that flat card's reference row and inspects:
 *   - whether any ``[data-reference-highlight]`` element appears in
 *     the ProseMirror DOM
 *   - whether its computed style matches the inline amber/outline
 *     specification (``background-color rgba(251, 191, 36, 0.35)``,
 *     ``outline 2px solid #d97706``, …)
 *
 * No assertions — this is for human verification. Writes a screenshot
 * to /tmp/ab02_flat_after_click.png for visual confirmation.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await ctx.newPage();

  page.on("pageerror", (err) => console.log("PAGEERROR:", err.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") console.log("CONSOLE ERROR:", msg.text());
  });

  await page.goto(`${BASE}/login`);
  await page.fill("#username", "admin");
  await page.fill("#password", "admin123");
  await Promise.all([
    page.waitForURL((u) => !u.href.includes("/login"), { timeout: 60000 }),
    page.click('button[type="submit"]'),
  ]);

  await page.goto(
    `${BASE}/clients/1/projects/4/chapters/20/files/541/language-review`,
    { waitUntil: "domcontentloaded" },
  );

  console.log("Waiting for ProseMirror (findings load may take ~5min on this chapter)…");
  await page.waitForSelector(".ProseMirror", { timeout: 900000 });
  console.log("ProseMirror ready.");
  await page.waitForTimeout(2500);

  // Switch to Abbreviations tab.
  await page.locator('[data-testid="chip-abbreviations"]').first().click();
  await page.waitForTimeout(1500);

  // Flat cards have ``[data-testid="flat-ab-reference"]`` — not
  // ``[data-testid="abbr-reference-row"]`` (that's the grouped card).
  const flatRows = page.locator('[data-testid="flat-ab-reference"]');
  const flatCount = await flatRows.count();
  console.log(`Flat-card reference rows: ${flatCount}`);
  if (flatCount === 0) {
    console.log("No flat-card reference rows. Dumping abbr headers:");
    const headers = await page.locator('[data-testid="abbr-group-header"]').allTextContents();
    console.log(`  headers: ${JSON.stringify(headers)}`);
    // Dump all visible finding card problem labels to confirm what's present.
    const flatCards = await page.locator('[data-testid="abbr-problem-label"]').allTextContents();
    console.log(`  problem labels (first 10): ${JSON.stringify(flatCards.slice(0, 10))}`);
    await page.screenshot({ path: "/tmp/ab02_flat_no_rows.png", fullPage: true });
    await browser.close();
    process.exit(1);
  }

  // Enumerate every flat ref row for broader verification.
  const allRefTexts = await page
    .locator('[data-testid="flat-ab-reference-text"]')
    .allTextContents();
  console.log(`All flat-card reference texts (${allRefTexts.length}):`);
  for (let i = 0; i < allRefTexts.length; i++) {
    console.log(`  [${i}] ${allRefTexts[i].slice(0, 80)}`);
  }
  // Click every flat ref row in turn and verify the highlight lands
  // over the correct text — not just the user's specific BP case.
  const perRowResults: any[] = [];
  for (let idx = 0; idx < allRefTexts.length; idx++) {
    const row = flatRows.nth(idx);
    const refText = allRefTexts[idx];
    await row.scrollIntoViewIfNeeded();
    await row.click();
    await page.waitForTimeout(800);
    const r = await page.evaluate(() => {
      const el = document.querySelector("[data-reference-highlight]") as HTMLElement | null;
      if (!el) return null;
      let paraEl: HTMLElement | null = el.parentElement;
      while (paraEl && !paraEl.hasAttribute("data-para-idx")) {
        paraEl = paraEl.parentElement;
      }
      return {
        highlightText: el.textContent ?? "",
        paraIdx: paraEl?.getAttribute("data-para-idx") ?? null,
      };
    });
    const ok = r && r.highlightText.trim() === refText.trim();
    perRowResults.push({ idx, refText, highlightText: r?.highlightText, paraIdx: r?.paraIdx, ok });
  }
  console.log("PER-ROW RESULTS:");
  for (const r of perRowResults) {
    console.log(
      `  [${r.idx}] ok=${r.ok}  expected=${JSON.stringify(r.refText.slice(0, 40))}  got=${JSON.stringify(r.highlightText?.slice(0, 40))}  paraIdx=${r.paraIdx}`,
    );
  }
  // Final click: prefer BP so the screenshot shows the user's exact case.
  let bpIdx = allRefTexts.findIndex((t) => /\bblood pressure\s*\(BP\)/i.test(t));
  if (bpIdx < 0) bpIdx = 0;
  const row = flatRows.nth(bpIdx);
  const refText = allRefTexts[bpIdx];
  console.log(`Final clicking row #${bpIdx}: ${refText?.slice(0, 120)}`);

  // Pre-click DOM state.
  const pre = await page.evaluate(() => ({
    hasRefHighlight: !!document.querySelector("[data-reference-highlight]"),
    highlightCount: document.querySelectorAll("[data-reference-highlight]").length,
  }));
  console.log(`PRE-click: ${JSON.stringify(pre)}`);

  // Click.
  await row.scrollIntoViewIfNeeded();
  await row.click();
  await page.waitForTimeout(2000);

  // Post-click DOM inspection. Also capture the SURROUNDING text of
  // the highlighted span (~40 chars either side) so we can see whether
  // the highlight is positioned OVER the target phrase or shifted.
  const post = await page.evaluate(() => {
    const els = Array.from(document.querySelectorAll("[data-reference-highlight]"));
    const withContext = els.map((el: any) => {
      const cs = getComputedStyle(el);
      // Find the enclosing paragraph and grab context.
      let paraEl: HTMLElement | null = el.parentElement;
      while (paraEl && !paraEl.hasAttribute("data-para-idx")) {
        paraEl = paraEl.parentElement;
      }
      const paraIdx = paraEl?.getAttribute("data-para-idx");
      const paraText = paraEl?.textContent ?? "";
      const spanText = el.textContent ?? "";
      const where = paraText.indexOf(spanText);
      const context =
        where >= 0
          ? paraText.slice(Math.max(0, where - 30), where + spanText.length + 30)
          : null;
      return {
        className: el.className,
        text: spanText,
        paraIdx,
        contextWindow: context,
        rect: (() => {
          const r = el.getBoundingClientRect();
          return { x: r.x, y: r.y, w: r.width, h: r.height };
        })(),
        style: {
          backgroundColor: cs.backgroundColor,
          outline: cs.outline,
          boxShadow: cs.boxShadow,
          borderBottom: cs.borderBottom,
          animation: cs.animation,
        },
      };
    });
    return { count: els.length, elements: withContext };
  });
  console.log(`POST-click: ${JSON.stringify(post, null, 2)}`);

  await page.screenshot({ path: "/tmp/ab02_flat_after_click.png", fullPage: false });
  console.log("Screenshot: /tmp/ab02_flat_after_click.png");

  await browser.close();
})();

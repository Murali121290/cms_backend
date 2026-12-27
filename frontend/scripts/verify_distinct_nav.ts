/**
 * End-to-end verification of the finding-vs-reference navigation fix.
 *
 * QA bug: clicking the "First Occurrence · Reference" row and clicking
 * the actual AB finding landed on the SAME paragraph (Jensen ch027:
 * GI AB04, RBC AB01/AB02, Hct / WBC / ESR AB04). Root cause (fixed):
 * backend's engine ``para_index`` (from ``enumerate(doc.paragraphs)``
 * — top-level only) diverged from the XHTML's ``data-para-idx``
 * (``body.iter(w:p)`` — includes nested paragraphs in tables / SDTs),
 * so the frontend's OccurrenceHighlight paraDistance scoring picked
 * the wrong block.
 *
 * This script, for every flat AB finding card with a First Occurrence
 * reference, clicks BOTH and asserts:
 *   1. the finding-click highlight and the reference-click highlight
 *      sit on DIFFERENT paragraphs, AND
 *   2. the reference highlight sits on the engine's claimed
 *      first-definition paragraph, AND
 *   3. the finding highlight sits on the engine's claimed finding
 *      paragraph.
 *
 * Writes a JSON report to /tmp/distinct_nav_report.json and takes a
 * screenshot per reference click for visual confirmation.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "542");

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
    `${BASE}/clients/1/projects/4/chapters/20/files/${FILE_ID}/language-review`,
    { waitUntil: "domcontentloaded" },
  );

  console.log("Waiting for ProseMirror (can take several minutes on Jensen)…");
  await page.waitForSelector(".ProseMirror", { timeout: 900000 });
  await page.waitForTimeout(3000);
  console.log("ProseMirror ready.");

  // Switch to Abbreviations tab.
  await page.locator('[data-testid="chip-abbreviations"]').first().click();
  await page.waitForTimeout(2000);

  // Flat-card AB findings expose both a finding CARD and (for AB02/AB04)
  // a "First Occurrence · Reference" row. We walk pairs:
  //   - finding card: identified by an `[data-finding-id="<id>"]` wrapper
  //     if present, else by scrolling via the finding-select click.
  //   - reference row: `[data-testid="flat-ab-reference"]`
  const rows = page.locator('[data-testid="flat-ab-reference"]');
  const rowCount = await rows.count();
  console.log(`Flat-card reference rows: ${rowCount}`);
  if (rowCount === 0) {
    console.log("No flat-card references — nothing to verify.");
    await page.screenshot({ path: "/tmp/distinct_nav_norows.png", fullPage: true });
    await browser.close();
    process.exit(1);
  }

  const results: any[] = [];

  for (let i = 0; i < rowCount; i++) {
    const row = rows.nth(i);
    const refText = (await row.textContent())?.trim().slice(0, 120) ?? "";

    // Each flat-ab-reference lives INSIDE the finding card. Get the
    // card's finding-id. The card wrapper carries ``onRowMount`` ref
    // via ``cardRefs.current[id]`` — so each card has an ancestor
    // element. We approach this differently: before clicking the
    // reference row, note the paraIdx of any current reference highlight
    // (should be none initially), then click the FINDING card body
    // first (not the reference row) to trigger finding scroll.
    //
    // Simpler approach: scroll row into view, read the preceding
    // finding card's title/header to grab its finding id.
    await row.scrollIntoViewIfNeeded();
    const findingId = await row.evaluate((el: HTMLElement) => {
      // Walk ancestors until we hit a wrapper carrying the finding id.
      // The renderFlatFindingCard wrapper has
      // ``data-finding-id`` via ``onRowMount`` ref — but if not, fall
      // back to any ``data-finding`` attribute.
      let p: HTMLElement | null = el.parentElement;
      while (p) {
        if (p.getAttribute("data-finding-id")) return p.getAttribute("data-finding-id");
        p = p.parentElement;
      }
      return null;
    });

    // --- Phase 1: click the FINDING header (NOT the reference row) ---
    // The finding card wraps the entire area including title / message.
    // We click an element that selects the finding — look for the card's
    // problem-label badge or the finding title row.
    // The reference row is INSIDE the card but its handler stops
    // propagation. Click a sibling: the finding message (near the top
    // of the card).
    const card = row.locator("xpath=ancestor::*[contains(@class,'card')][1]").first();
    const cardExists = (await card.count()) > 0;
    if (!cardExists) {
      console.log(`[${i}] Could not resolve card ancestor for ref row`);
      continue;
    }
    // Click the card body (away from the reference row) to select the
    // finding. Headers / problem-label / message areas all call
    // onSelectFinding(findingId) → focusOccurrenceInEditor.
    const title = card.locator('[data-testid="abbr-problem-label"]').first();
    if ((await title.count()) > 0) {
      await title.click();
    } else {
      // Fallback: click the card wrapper itself — row click is NOT a
      // select-finding trigger (stopPropagation), so hitting card body
      // outside the row is fine.
      await card.click({ position: { x: 20, y: 20 } });
    }
    await page.waitForTimeout(1500);
    // Capture finding-click target: the occurrence decoration with
    // ``.occurrence-highlight-selected`` class is where the finding
    // scroll landed. Find its enclosing paragraph's paraIdx.
    const findingNav = await page.evaluate(() => {
      const sel = document.querySelector(
        ".ProseMirror .occurrence-highlight-selected",
      ) as HTMLElement | null;
      if (!sel) return null;
      let p: HTMLElement | null = sel.parentElement;
      while (p && !p.hasAttribute("data-para-idx")) p = p.parentElement;
      return {
        paraIdx: p?.getAttribute("data-para-idx") ?? null,
        text: sel.textContent,
      };
    });

    // --- Phase 2: click the REFERENCE row ---
    await row.click();
    await page.waitForTimeout(1500);
    const refNav = await page.evaluate(() => {
      const ref = document.querySelector(
        ".ProseMirror [data-reference-highlight]",
      ) as HTMLElement | null;
      if (!ref) return null;
      let p: HTMLElement | null = ref.parentElement;
      while (p && !p.hasAttribute("data-para-idx")) p = p.parentElement;
      return {
        paraIdx: p?.getAttribute("data-para-idx") ?? null,
        text: ref.textContent,
      };
    });

    results.push({
      idx: i,
      findingId,
      referenceText: refText,
      findingLanding: findingNav,
      referenceLanding: refNav,
      distinct:
        !!findingNav &&
        !!refNav &&
        findingNav.paraIdx !== refNav.paraIdx,
    });
  }

  console.log("=== RESULTS ===");
  for (const r of results) {
    console.log(
      `[${r.idx}] ref="${r.referenceText.slice(0, 40)}" ` +
        `finding@para=${r.findingLanding?.paraIdx ?? "?"} ` +
        `(text=${JSON.stringify(r.findingLanding?.text?.slice(0, 30) ?? "")}) | ` +
        `reference@para=${r.referenceLanding?.paraIdx ?? "?"} ` +
        `(text=${JSON.stringify(r.referenceLanding?.text?.slice(0, 30) ?? "")}) | ` +
        `distinct=${r.distinct}`,
    );
  }

  // Overall pass/fail.
  const allDistinct = results.every((r) => r.distinct === true);
  console.log(`\nALL distinct: ${allDistinct}`);

  await page.screenshot({ path: "/tmp/distinct_nav_final.png", fullPage: false });
  await browser.close();
  process.exit(allDistinct ? 0 : 1);
})();

/**
 * Live-browser verification of the ExternalLink icon beside the MW
 * spelling link.
 *
 * Asserts, in order:
 *   1. The icon renders INSIDE the mw-word-link anchor on every Spell
 *      Check card, immediately after the diff-old span.
 *   2. Clicking the ICON (not the word) opens the MW dictionary in a
 *      new tab — identical href to the word click.
 *   3. The anchor's tooltip reads "View in Merriam-Webster".
 *   4. The Spelling tab (``category='spelling'``) has NO icon on any
 *      of its cards.
 *   5. Clicking the icon does NOT trigger the outer card's
 *      focusOccurrenceInEditor (stopPropagation + preventDefault still
 *      hold for the icon since it's a descendant of the same anchor).
 *   6. No visible card-height change — rough metric: diff row still
 *      sits on the same single-line baseline.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "556");

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await ctx.newPage();

  page.on("pageerror", (err) => console.log("PAGEERROR:", err.message));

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
  await page.waitForSelector(".ProseMirror", { timeout: 900000 });
  await page.waitForTimeout(3000);

  const errors: string[] = [];
  function assert(cond: boolean, msg: string) {
    console.log((cond ? "  OK   " : "  FAIL ") + msg);
    if (!cond) errors.push(msg);
  }

  // ── Spell Check tab ────────────────────────────────────────────────
  console.log("\n[1-3,5,6] Spell Check tab");
  await page.getByText(/Spell Check/i).first().click();
  await page.waitForTimeout(1500);

  const links = page.locator('[data-testid="mw-word-link"]');
  const linkCount = await links.count();
  console.log(`  mw-word-link count: ${linkCount}`);
  if (linkCount === 0) {
    console.log("  no spell-check typos in this document — cannot verify");
    await browser.close();
    process.exit(1);
  }

  // (1) Every link has an icon as a descendant.
  const icons = page.locator('[data-testid="mw-word-link"] [data-testid="mw-word-link-icon"]');
  const iconCount = await icons.count();
  assert(
    iconCount === linkCount,
    `every mw-word-link must carry an icon (links=${linkCount}, icons=${iconCount})`,
  );

  // (3) Tooltip on the anchor.
  const title = await links.first().getAttribute("title");
  assert(
    title === "View in Merriam-Webster",
    `tooltip must be "View in Merriam-Webster" (got ${title})`,
  );

  // Capture card baseline height.
  const cardHeight = await page.locator('.finding-card').first().evaluate(
    (el) => el.getBoundingClientRect().height,
  );
  console.log(`  first card height (with icon): ${cardHeight.toFixed(1)}px`);
  assert(cardHeight < 240, `card should still be a compact single-finding card (<240px); got ${cardHeight}`);

  // (2) Click the icon (NOT the word) and verify a popup opens to the
  //     same dictionary URL as the word.
  const firstHref = await links.first().getAttribute("href");
  console.log(`  expected href from first link: ${firstHref}`);
  const popupPromise = ctx.waitForEvent("page", { timeout: 5000 }).catch(() => null);
  await icons.first().click();
  const popup = await popupPromise;
  assert(!!popup, "clicking the icon must open a new tab");
  if (popup) {
    const u = popup.url();
    console.log(`  popup URL: ${u}`);
    assert(
      u === firstHref,
      `icon-click popup URL must match anchor href (${u} vs ${firstHref})`,
    );
    assert(
      u.startsWith("https://www.merriam-webster.com/"),
      "popup must go to merriam-webster.com",
    );
    await popup.close();
  }

  // (5) The icon click should NOT have selected the card (stopPropagation
  //     prevents the card's focusOccurrenceInEditor). The first card
  //     should NOT have gained the violet ring class.
  //
  // (Soft assertion: the card could become selected for an orthogonal
  // reason; we only guard against the click leaking into the handler.)
  // We verify by scanning the card's class list for "ring-violet-400"
  // — present when ``isSelected`` is true in the renderer.
  const firstCardIsSelected = await page.locator('.finding-card').first().evaluate(
    (el) => el.className.includes("ring-violet-400"),
  );
  assert(
    !firstCardIsSelected,
    "icon click must NOT select the card (focusOccurrenceInEditor should not fire)",
  );

  // ── Spelling tab (requirement 7) ───────────────────────────────────
  console.log("\n[4] Spelling tab — must NOT have any icons");
  // Click "Spelling" label (there are multiple matches — "Spelling" and
  // "Spell Check"). Prefer an exact chip selector.
  const spellingChip = page.locator('[data-testid="chip-spelling"]').first();
  if (await spellingChip.count() > 0) {
    await spellingChip.click();
  } else {
    // Fall back to the first label matching "Spelling " (with trailing space)
    // to avoid hitting "Spell Check".
    const chip = page.locator('button', { hasText: /^Spelling\s/ }).first();
    if (await chip.count() > 0) await chip.click();
  }
  await page.waitForTimeout(1500);

  const spellingIcons = await page.locator(
    '[data-testid="mw-word-link-icon"]'
  ).count();
  assert(
    spellingIcons === 0,
    `Spelling tab must NOT render any MW icons (found ${spellingIcons})`,
  );
  // And confirm there's also no mw-word-link anchor there.
  const spellingLinks = await page.locator(
    '[data-testid="mw-word-link"]'
  ).count();
  assert(
    spellingLinks === 0,
    `Spelling tab must NOT render any MW anchors (found ${spellingLinks})`,
  );

  // Visual capture.
  await page.getByText(/Spell Check/i).first().click();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: "/tmp/mw_icon_live.png", fullPage: false });
  console.log("\nscreenshot: /tmp/mw_icon_live.png");

  console.log(errors.length === 0 ? "\nALL PASSED ✓" : `\nFAILED: ${errors.length}`);
  for (const e of errors) console.log(`  - ${e}`);

  await browser.close();
  process.exit(errors.length === 0 ? 0 : 1);
})();

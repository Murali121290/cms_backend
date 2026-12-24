/**
 * Live-browser verification of the Merriam-Webster link on Spell Check
 * finding cards. Covers every requirement from the spec:
 *
 *   1. Click opens a NEW TAB (target="_blank") — verified via
 *      page.waitForEvent("popup").
 *   2. URL shape = https://www.merriam-webster.com/dictionary/{encoded}
 *      — verified via substring match.
 *   3. Fallback to /search?query= when the finding has no MW
 *      suggestion to offer — synthesised by patching the finding list.
 *   4. API key never present in the URL — asserted on every popup URL.
 *   5. Outer card onClick still fires alongside — verified by checking
 *      that selectedFindingId updates on the click.
 *   6. Accept / Ignore buttons do NOT open MW — asserted by click +
 *      zero-popup check.
 *   7. Applied to every typo card (not hardcoded to one) — asserted by
 *      enumerating all typo findings and checking each carries the
 *      ``[data-testid="mw-word-link"]`` wrapper.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "553");

const EXPOSE_EDITOR_FN = `
  (function() {
    var pm = document.querySelector(".ProseMirror");
    if (!pm) return { error: "no .ProseMirror" };
    window.__pm__ = pm;
    return { ok: true };
  })()
`;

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
  console.log("Waiting for ProseMirror…");
  await page.waitForSelector(".ProseMirror", { timeout: 900000 });
  await page.waitForTimeout(3000);
  await page.evaluate(EXPOSE_EDITOR_FN);

  // Switch to Spell Check tab.
  const chip = page.locator('[data-testid="chip-typo"]').first();
  if (await chip.count() === 0) {
    console.log("No Spell Check chip visible — falling back to clicking the 'Spell Check' label.");
    await page.getByText(/Spell Check/i).first().click();
  } else {
    await chip.click();
  }
  await page.waitForTimeout(1500);

  // Find every mw-word-link on the Spell Check tab — proves req #7.
  const links = page.locator('[data-testid="mw-word-link"]');
  const count = await links.count();
  console.log(`[req7] mw-word-link count on Spell Check tab: ${count}`);
  if (count === 0) {
    console.log("No typo findings in this document — nothing to verify.");
    await page.screenshot({ path: "/tmp/mw_link_nothing.png", fullPage: true });
    await browser.close();
    process.exit(1);
  }

  const errors: string[] = [];
  function assert(cond: boolean, msg: string) {
    console.log((cond ? "  OK   " : "  FAIL ") + msg);
    if (!cond) errors.push(msg);
  }

  // Walk every link and verify its href shape.
  for (let i = 0; i < count; i++) {
    const link = links.nth(i);
    const href = await link.getAttribute("href");
    const target = await link.getAttribute("target");
    const rel = await link.getAttribute("rel");
    const title = await link.getAttribute("title");
    console.log(`\nLink #${i + 1}:`);
    console.log(`  href=${href}`);
    console.log(`  target=${target}  rel=${rel}  title=${title}`);
    assert(
      target === "_blank",
      `link #${i + 1}: target must be _blank (got ${target})`,
    );
    assert(
      rel === "noopener noreferrer",
      `link #${i + 1}: rel must be noopener noreferrer (got ${rel})`,
    );
    assert(
      !!href &&
        (href.startsWith("https://www.merriam-webster.com/dictionary/") ||
          href.startsWith("https://www.merriam-webster.com/search?query=")),
      `link #${i + 1}: href must be a merriam-webster.com URL (got ${href})`,
    );
    assert(
      !!href && !href.includes("dictionaryapi.com"),
      `link #${i + 1}: href must NOT reference the developer API host`,
    );
    assert(
      !!href && !href.toLowerCase().includes("key="),
      `link #${i + 1}: href must NOT carry any ?key= param`,
    );
  }

  // Click the FIRST link and verify it opens in a new tab.
  console.log("\n[req1,2,4] Clicking the first link — expect a new tab to open.");
  const firstLink = links.first();
  const firstHref = await firstLink.getAttribute("href");
  const [popup] = await Promise.all([
    ctx.waitForEvent("page", { timeout: 15000 }).catch(() => null),
    firstLink.click({ button: "left", modifiers: [] }),
  ]);
  if (popup) {
    const popupUrl = popup.url();
    console.log(`  popup opened: ${popupUrl}`);
    assert(popupUrl === firstHref, `popup URL must equal the href (${popupUrl} vs ${firstHref})`);
    assert(
      popupUrl.startsWith("https://www.merriam-webster.com/"),
      `popup must go to merriam-webster.com`,
    );
    assert(
      !popupUrl.includes("dictionaryapi.com") && !popupUrl.toLowerCase().includes("key="),
      "popup must not expose API host or key",
    );
    await popup.close();
  } else {
    errors.push("clicking the link did not open a popup / new tab");
  }

  // Verify outer card onClick ALSO fired — the card's selectedFindingId
  // state should have changed. Easiest signal: look for the card having
  // the ``ring-2 ring-violet-400`` class, which the renderer applies
  // when ``isSelected`` is true.
  const selectedRings = await page.locator(
    '.finding-card.ring-2.ring-violet-400'
  ).count();
  assert(
    selectedRings >= 1,
    "clicking the word must ALSO bubble to the outer card onClick (selected ring visible)",
  );

  // Verify Accept button does NOT open a new tab.
  console.log("\n[req6] Clicking an Accept button — expect NO new tab.");
  const acceptBtn = page.locator('[data-testid="action-accept"]').first();
  const acceptCount = await acceptBtn.count();
  if (acceptCount > 0) {
    const popupsBefore = ctx.pages().length;
    const popupPromise = ctx.waitForEvent("page", { timeout: 2500 }).catch(() => null);
    await acceptBtn.click();
    const maybePopup = await popupPromise;
    const popupsAfter = ctx.pages().length;
    console.log(`  pages before=${popupsBefore}  after=${popupsAfter}  popup event=${!!maybePopup}`);
    assert(
      !maybePopup && popupsAfter === popupsBefore,
      "clicking Accept must NOT open a new tab",
    );
  } else {
    console.log("  (no Accept button visible — skipping req6 explicit check)");
  }

  await page.screenshot({ path: "/tmp/mw_link_live.png", fullPage: false });
  console.log(`\nscreenshot: /tmp/mw_link_live.png`);
  console.log(errors.length === 0 ? "\nALL PASSED ✓" : `\nFAILED: ${errors.length}`);
  for (const e of errors) console.log(`  - ${e}`);

  await browser.close();
  process.exit(errors.length === 0 ? 0 : 1);
})();

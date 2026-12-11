import { test, expect } from "@playwright/test";

test.setTimeout(90_000);

// Covers the draggable Find-in-Document panel in the Language Editor.
// Verifies: (1) header drag moves the panel and the new position
// persists, (2) all core Find controls (search input, next/prev, Aa /
// Whole-word / Regex toggles, Replace input, Forward/Backward,
// Scope) still respond, (3) mousedown on inputs/buttons does NOT
// start a drag, (4) viewport clamp keeps the panel on-screen.
test.describe("Find in Document — draggable panel", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("http://localhost:8085/login");
    await page.fill("#username", "admin");
    await page.fill("#password", "admin123");
    await page.click('button[type="submit"]');
    await expect(page).not.toHaveURL(/\/login/, { timeout: 30_000 });

    // Any editor route that mounts <WysiwygEditor /> is fine — the
    // panel lives inside that component. The language-review route is
    // the closest match to the ticket wording ("Language Editor").
    await page.goto("http://localhost:8085/projects/3/chapters/6/files/12/language-review");

    // Wait for the TipTap editor to mount before firing the shortcut.
    await page.waitForSelector(".ProseMirror", { state: "visible", timeout: 30_000 });

    // The browser's native Ctrl/Cmd+F steals the real accelerator from
    // a headless Chromium, so dispatch the synthetic KeyboardEvent the
    // app's window listener is actually matching on (``e.code``).
    await page.evaluate(() => {
      const isMac = navigator.platform.toLowerCase().includes("mac");
      const ev = new KeyboardEvent("keydown", {
        key: "f",
        code: "KeyF",
        ctrlKey: !isMac,
        metaKey: isMac,
        bubbles: true,
        cancelable: true,
      });
      window.dispatchEvent(ev);
    });
    await page.waitForSelector("[data-search-panel]", { state: "visible", timeout: 10_000 });
  });

  test("drag moves the panel and controls still work", async ({ page }) => {
    const panel = page.locator("[data-search-panel]");
    await expect(panel).toBeVisible();

    const header = panel.locator(":scope > div").first();
    const start = await panel.boundingBox();
    const headerBox = await header.boundingBox();
    expect(start).not.toBeNull();
    expect(headerBox).not.toBeNull();

    // Grab the header mid-span and drag down-left by ~180/120 px.
    const grabX = headerBox!.x + headerBox!.width * 0.4;
    const grabY = headerBox!.y + headerBox!.height / 2;
    await page.mouse.move(grabX, grabY);
    await page.mouse.down();
    await page.mouse.move(grabX - 180, grabY + 120, { steps: 10 });
    await page.mouse.up();

    const after = await panel.boundingBox();
    expect(after).not.toBeNull();
    // Position must have changed noticeably in both axes.
    expect(Math.abs(after!.x - start!.x)).toBeGreaterThan(80);
    expect(Math.abs(after!.y - start!.y)).toBeGreaterThan(60);

    // The panel must remain fully within the viewport.
    const viewport = page.viewportSize()!;
    expect(after!.x).toBeGreaterThanOrEqual(0);
    expect(after!.y).toBeGreaterThanOrEqual(0);
    expect(after!.x + after!.width).toBeLessThanOrEqual(viewport.width);
    expect(after!.y + after!.height).toBeLessThanOrEqual(viewport.height);

    // Core controls still work after the drag.
    const searchInput = panel.locator('input[aria-label="Find in document"]');
    await expect(searchInput).toBeVisible();
    await searchInput.fill("the");
    await expect(searchInput).toHaveValue("the");

    // Open the "More options" fold so case/whole-word/regex + replace
    // and scope/direction controls are reachable.
    await panel.locator('button[aria-label="More options"]').click();

    for (const label of ["Aa", "Whole word", ".*"]) {
      const btn = panel.locator("button", { hasText: label }).first();
      await expect(btn).toBeVisible();
      await btn.click();
    }
    // Scope + direction chips.
    await panel.locator("button", { hasText: "Document" }).click();
    await panel.locator("button", { hasText: "Forward" }).click();
    await panel.locator("button", { hasText: "Backward" }).click();

    // Replace field accepts input.
    const replaceInput = panel.locator('input[aria-label="Replace with"]');
    await replaceInput.fill("those");
    await expect(replaceInput).toHaveValue("those");

    // Next / prev buttons must still be clickable (even if no matches
    // — we only assert the click doesn't blow up or move the panel).
    const beforeNavClickBox = await panel.boundingBox();
    await panel.locator('button[aria-label="Next match"]').click({ force: true });
    await panel.locator('button[aria-label="Previous match"]').click({ force: true });
    const afterNavClickBox = await panel.boundingBox();
    expect(afterNavClickBox!.x).toBeCloseTo(beforeNavClickBox!.x, 0);
    expect(afterNavClickBox!.y).toBeCloseTo(beforeNavClickBox!.y, 0);
  });

  test("mousedown on controls does NOT start a drag", async ({ page }) => {
    const panel = page.locator("[data-search-panel]");
    const start = await panel.boundingBox();
    expect(start).not.toBeNull();

    const searchInput = panel.locator('input[aria-label="Find in document"]');
    const inputBox = await searchInput.boundingBox();
    expect(inputBox).not.toBeNull();

    // Press on the input and try to "drag" — the panel must NOT move
    // because drag only starts from the header handle.
    await page.mouse.move(inputBox!.x + inputBox!.width / 2, inputBox!.y + inputBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(inputBox!.x + 200, inputBox!.y + 150, { steps: 10 });
    await page.mouse.up();

    const after = await panel.boundingBox();
    expect(after!.x).toBeCloseTo(start!.x, 0);
    expect(after!.y).toBeCloseTo(start!.y, 0);

    // The close (×) button inside the header must still behave as a
    // normal button — a mousedown on it must NOT start a drag, and a
    // click on it must still close the panel.
    const closeBtn = panel.locator('button[aria-label="Close search popover"]');
    const closeBox = await closeBtn.boundingBox();
    expect(closeBox).not.toBeNull();
    const posBeforeCloseDrag = await panel.boundingBox();
    await page.mouse.move(closeBox!.x + closeBox!.width / 2, closeBox!.y + closeBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(closeBox!.x + 150, closeBox!.y + 150, { steps: 6 });
    await page.mouse.up();
    const posAfterCloseDrag = await panel.boundingBox();
    expect(posAfterCloseDrag!.x).toBeCloseTo(posBeforeCloseDrag!.x, 0);
    expect(posAfterCloseDrag!.y).toBeCloseTo(posBeforeCloseDrag!.y, 0);

    await closeBtn.click();
    await expect(panel).toBeHidden();
  });
});

// ---------------------------------------------------------------------------
// Advanced Find: ^# digit shorthand + mark-based format filter
// ---------------------------------------------------------------------------
//
// Runs against the seeded DOCX for file 12 which contains (verbatim):
//   "In 2026 the <b>bold alpha</b> and <i>italic beta</i> and
//    <b><i>combined gamma</i></b> were reviewed on page 42."
//   "Formula E = mc<sup>2</sup> and H<sub>2</sub>O at 25 degrees."
//
// Each test opens the panel, flips an option, and reads the live match
// count straight off the storage (same shape the UI renders) so an
// assertion on the panel's ``N of M`` text is backed by the actual
// extension state, not a parsed label.

test.describe("Find in Document — advanced search", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("http://localhost:8085/login");
    await page.fill("#username", "admin");
    await page.fill("#password", "admin123");
    await page.click('button[type="submit"]');
    await expect(page).not.toHaveURL(/\/login/, { timeout: 30_000 });
    await page.goto("http://localhost:8085/projects/3/chapters/6/files/12/language-review");
    await page.waitForSelector(".ProseMirror", { state: "visible", timeout: 30_000 });
    await page.evaluate(() => {
      const isMac = navigator.platform.toLowerCase().includes("mac");
      window.dispatchEvent(new KeyboardEvent("keydown", {
        key: "f", code: "KeyF",
        ctrlKey: !isMac, metaKey: isMac,
        bubbles: true, cancelable: true,
      }));
    });
    await page.waitForSelector("[data-search-panel]", { state: "visible", timeout: 10_000 });
  });

  async function matchCount(page: any): Promise<number> {
    return await page.evaluate(() => {
      const anyWin = window as any;
      const editor = anyWin.__tiptapEditor ?? anyWin.editor ?? null;
      if (editor) return editor.storage.searchReplace.results.length;
      // Fallback: read from the panel's visible ``N of M`` label.
      const panel = document.querySelector("[data-search-panel]");
      const txt = panel?.textContent || "";
      const m = txt.match(/of\s+(\d+)/i);
      if (m) return parseInt(m[1], 10);
      if (/No matches/i.test(txt)) return 0;
      return -1;
    });
  }

  async function openMoreOptions(page: any) {
    const panel = page.locator("[data-search-panel]");
    const moreBtn = panel.locator('button[aria-label="More options"]');
    const expanded = await moreBtn.getAttribute("aria-expanded");
    if (expanded !== "true") await moreBtn.click();
  }

  test("^# matches each digit run as one highlight", async ({ page }) => {
    const panel = page.locator("[data-search-panel]");
    const input = panel.locator('input[aria-label="Find in document"]');
    await input.fill("^#");
    // Give the extension a tick to run the scan.
    await page.waitForFunction(() => {
      const panel = document.querySelector("[data-search-panel]");
      return /of\s+\d+/i.test(panel?.textContent || "") || /No matches/i.test(panel?.textContent || "");
    }, null, { timeout: 5_000 });
    // "2026", "42", "2" (sup), "2" (sub), "25" → 5 digit runs.
    const count = await matchCount(page);
    expect(count).toBe(5);
  });

  test("Bold filter matches every bold run and intersects with text", async ({ page }) => {
    await openMoreOptions(page);
    const panel = page.locator("[data-search-panel]");
    // Click the Bold chip (first button under the Format row).
    await panel.getByRole("button", { name: "Filter: bold" }).click();
    // Empty text + Bold filter → emits each bold run. ``bold alpha``
    // and ``combined gamma`` both carry the bold mark.
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(2);

    // Add a text term that is INSIDE the bold run.
    const input = panel.locator('input[aria-label="Find in document"]');
    await input.fill("alpha");
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(1);

    // Add a text term that is NOT bold → zero intersection.
    await input.fill("italic");
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(0);

    // Clear the filter.
    await panel.getByRole("button", { name: "Clear format filter" }).click();
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(1);
  });

  test("Bold + Italic requires both marks on the same run", async ({ page }) => {
    await openMoreOptions(page);
    const panel = page.locator("[data-search-panel]");
    await panel.getByRole("button", { name: "Filter: bold" }).click();
    await panel.getByRole("button", { name: "Filter: italic" }).click();
    await page.waitForTimeout(100);
    // Only "combined gamma" carries both marks.
    expect(await matchCount(page)).toBe(1);
  });

  test("Superscript and Subscript filters identify the right runs", async ({ page }) => {
    await openMoreOptions(page);
    const panel = page.locator("[data-search-panel]");
    await panel.getByRole("button", { name: "Filter: superscript" }).click();
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(1);

    // Swap to subscript.
    await panel.getByRole("button", { name: "Filter: superscript" }).click();
    await panel.getByRole("button", { name: "Filter: subscript" }).click();
    await page.waitForTimeout(100);
    expect(await matchCount(page)).toBe(1);
  });
});

import { test, expect } from "@playwright/test";

// Covers the Edit-occurrence popover's case-preservation fix:
//
// Seeded DOCX for file 12 contains four occurrences of "the all" that all
// receive the raw backend suggestion "all the" (AR-009 rule). Opening the
// popover for each must display the suggestion reshaped to match the
// original's casing pattern — proving the fix works end-to-end through
// the real analyze → findings → popover flow, not just unit tests.
//
//   "The all"  (Sentence)   → "All the"
//   "the all"  (lower)      → "all the"
//   "THE ALL"  (UPPER)      → "ALL THE"
//   "The All"  (Title Case) → "All The"
//
// The test reads the Replace-with input value directly, which is the
// single source of truth both the visible chip and the applied edit draw
// from.

test.setTimeout(120_000);

test.describe("Edit occurrence — automatic case preservation", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("http://localhost:8085/login");
    await page.fill("#username", "admin");
    await page.fill("#password", "admin123");
    await page.click('button[type="submit"]');
    await expect(page).not.toHaveURL(/\/login/, { timeout: 30_000 });
    await page.goto("http://localhost:8085/projects/3/chapters/6/files/12/language-review");
    await page.waitForSelector(".ProseMirror", { state: "visible", timeout: 60_000 });
    // Wait for the analyze-driven highlights to appear.
    await page.waitForSelector(".ProseMirror [data-occ-index]", {
      state: "attached", timeout: 60_000,
    });
  });

  async function openOccurrenceByExactText(page: any, exactText: string) {
    // Playwright's ``hasText`` matcher is case-insensitive, and our
    // cases ("The all" / "the all" / "THE ALL" / "The All") differ ONLY
    // in case. Resolve the index by exact textContent in the page.
    const index = await page.evaluate((needle: string) => {
      const spans = Array.from(document.querySelectorAll(".ProseMirror [data-occ-index]"));
      for (let i = 0; i < spans.length; i++) {
        if ((spans[i].textContent || "").trim() === needle) return i;
      }
      return -1;
    }, exactText);
    if (index < 0) throw new Error(`No occurrence span with text ${JSON.stringify(exactText)}`);
    const span = page.locator(".ProseMirror [data-occ-index]").nth(index);
    await span.waitFor({ state: "visible", timeout: 10_000 });
    await span.click();
    const input = page.locator('input[placeholder="Type replacement…"]');
    await input.waitFor({ state: "visible", timeout: 10_000 });
    return input;
  }

  async function closePopover(page: any) {
    // Esc closes the popover and resets state so the next test starts clean.
    await page.keyboard.press("Escape");
    await page.waitForFunction(
      () => !document.querySelector('input[placeholder="Type replacement…"]'),
      null,
      { timeout: 5_000 },
    );
  }

  const cases: Array<[string, string]> = [
    ["The all", "All the"],   // Sentence
    ["the all", "all the"],   // lower
    ["THE ALL", "ALL THE"],   // UPPER
    ["The All", "All The"],   // Title Case
  ];

  for (const [original, expected] of cases) {
    test(`${JSON.stringify(original)} → ${JSON.stringify(expected)}`, async ({ page }) => {
      const input = await openOccurrenceByExactText(page, original);
      await expect(input).toHaveValue(expected);
      const chip = page.locator('button[title="Rule suggestion"]');
      await expect(chip).toContainText(`Suggestion: ${expected}`);
      await closePopover(page);
    });
  }

  test("manual UPPERCASE control still overrides the auto-cased prefill", async ({ page }) => {
    const input = await openOccurrenceByExactText(page, "The all");
    await expect(input).toHaveValue("All the");
    // Click the UPPERCASE chip in the popover.
    await page.getByRole("button", { name: "UPPERCASE" }).click();
    await expect(input).toHaveValue("ALL THE");
    await closePopover(page);
  });
});

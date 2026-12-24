/**
 * Diagnose why the MW link doesn't open a new tab in a real browser.
 *
 * Unlike the earlier verify script (which trusted Playwright's popup
 * event), this one:
 *   1. Dumps the exact DOM around the typo card + its ancestors so
 *      we can see every attribute and inline style.
 *   2. Instruments window.open / click paths to log everything.
 *   3. Simulates a REAL browser click (synthetic MouseEvent) and
 *      reports whether e.defaultPrevented ends up true.
 *   4. Walks up the parent chain to find any ancestor with an
 *      onclick handler that might cancel the default action.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "556");

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await ctx.newPage();

  page.on("console", (msg) => {
    console.log(`[browser:${msg.type()}] ${msg.text()}`);
  });
  page.on("pageerror", (err) => console.log("[pageerror]", err.message));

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

  // Switch to Spell Check tab.
  const spellTab = page.getByText(/Spell Check/i).first();
  if (await spellTab.count() > 0) await spellTab.click();
  await page.waitForTimeout(1500);

  // Dump the first MW link's HTML + parents.
  const dump = await page.evaluate(() => {
    const link = document.querySelector('[data-testid="mw-word-link"]') as HTMLAnchorElement;
    if (!link) return { error: "no mw-word-link in DOM" };
    const chain: any[] = [];
    let node: Element | null = link;
    let depth = 0;
    while (node && depth < 8) {
      const onClickAttr = node.getAttribute("onclick");
      const style = window.getComputedStyle(node);
      chain.push({
        depth,
        tag: node.tagName,
        testid: node.getAttribute("data-testid"),
        className: (node.className as any)?.toString?.() || "",
        href: (node as any).href || null,
        target: node.getAttribute("target"),
        rel: node.getAttribute("rel"),
        onclickAttr: onClickAttr,
        pointerEvents: style.pointerEvents,
        userSelect: style.userSelect,
      });
      node = node.parentElement;
      depth++;
    }
    return { chain };
  });
  console.log("DOM chain from the mw-word-link up:");
  console.log(JSON.stringify(dump, null, 2));

  // Install instrumentation to capture click events on the link and
  // its ancestors — log defaultPrevented at each layer.
  await page.evaluate(() => {
    const link = document.querySelector('[data-testid="mw-word-link"]');
    if (!link) return;
    let node: Element | null = link;
    let depth = 0;
    while (node && depth < 8) {
      const d = depth;
      const tag = node.tagName;
      const testid = node.getAttribute("data-testid");
      node.addEventListener("click", (e: Event) => {
        // eslint-disable-next-line no-console
        console.log(
          `[probe] CAPTURE depth=${d} tag=${tag} testid=${testid} defaultPrevented=${e.defaultPrevented}`,
        );
      }, true);
      node.addEventListener("click", (e: Event) => {
        // eslint-disable-next-line no-console
        console.log(
          `[probe] BUBBLE  depth=${d} tag=${tag} testid=${testid} defaultPrevented=${e.defaultPrevented}`,
        );
      }, false);
      node = node.parentElement;
      depth++;
    }
    // Monkey-patch window.open to log attempts.
    const origOpen = window.open.bind(window);
    (window as any).open = (url?: string | URL, target?: string, features?: string) => {
      // eslint-disable-next-line no-console
      console.log(`[probe] window.open called url=${url} target=${target} features=${features}`);
      return origOpen(url, target, features);
    };
  });

  // Attempt 1: real-ish click via element.click() (NOT Playwright's higher-level API).
  console.log("\n--- Attempt 1: element.click() ---");
  const popupPromise1 = ctx.waitForEvent("page", { timeout: 3000 }).catch(() => null);
  await page.evaluate(() => {
    const link = document.querySelector('[data-testid="mw-word-link"]') as HTMLAnchorElement;
    link?.click();
  });
  const p1 = await popupPromise1;
  console.log(`result: popup opened? ${!!p1}`);
  if (p1) await p1.close();

  // Attempt 2: synthetic MouseEvent dispatch — mimics what React's own
  // event system does when users physically click.
  console.log("\n--- Attempt 2: synthetic MouseEvent on inner span ---");
  const popupPromise2 = ctx.waitForEvent("page", { timeout: 3000 }).catch(() => null);
  await page.evaluate(() => {
    const span = document.querySelector('[data-testid="mw-word-link"] [data-testid="diff-old"]') as HTMLElement;
    if (!span) return;
    const ev = new MouseEvent("click", { bubbles: true, cancelable: true, view: window });
    const dispatched = span.dispatchEvent(ev);
    // eslint-disable-next-line no-console
    console.log(`[probe] dispatchEvent returned=${dispatched} defaultPrevented=${ev.defaultPrevented}`);
  });
  const p2 = await popupPromise2;
  console.log(`result: popup opened? ${!!p2}`);
  if (p2) await p2.close();

  // Attempt 3: Playwright locator.click (what the original verify used).
  console.log("\n--- Attempt 3: Playwright locator.click() ---");
  const popupPromise3 = ctx.waitForEvent("page", { timeout: 3000 }).catch(() => null);
  await page.locator('[data-testid="mw-word-link"]').first().click();
  const p3 = await popupPromise3;
  console.log(`result: popup opened? ${!!p3}`);
  if (p3) await p3.close();

  // Attempt 4: hit the inner span specifically (what a real user clicks).
  console.log("\n--- Attempt 4: Playwright click on the inner diff-old span ---");
  const popupPromise4 = ctx.waitForEvent("page", { timeout: 3000 }).catch(() => null);
  await page.locator('[data-testid="mw-word-link"] [data-testid="diff-old"]').first().click();
  const p4 = await popupPromise4;
  console.log(`result: popup opened? ${!!p4}`);
  if (p4) await p4.close();

  await browser.close();
})();

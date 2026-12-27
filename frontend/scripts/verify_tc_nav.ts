/**
 * Live-browser verification of the Word-style Track Changes navigation.
 *
 * Opens the editor on file 542 (any editor-mounted page works — the
 * Technical Review page avoids the slow Language-Edit findings fetch),
 * injects a handful of tracked insertions and deletions into the live
 * document via the editor's own commands, then clicks the new toolbar
 * Next / Previous buttons and inspects:
 *
 *   • the buttons appear only when tracked changes exist
 *   • Next walks changes in document order
 *   • Previous walks them backwards
 *   • the counter "N / total" reflects the active change
 *   • disabled states hit at both boundaries
 *   • after an Accept, the counter / list shrinks and nav still works
 *   • the selection rectangle after Next/Previous sits ON the change
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "542");

const EXPOSE_EDITOR_FN = `
  (function() {
    var pm = document.querySelector(".ProseMirror");
    if (!pm) return { error: "no .ProseMirror" };
    function walkFiber(root) {
      var fiber = root;
      while (fiber) {
        var sn = fiber.stateNode;
        if (sn && sn.editor && sn.editor.view) return sn.editor;
        var mp = fiber.memoizedProps;
        if (mp && mp.editor && mp.editor.view) return mp.editor;
        if (fiber.ref && fiber.ref.current && fiber.ref.current.editor) return fiber.ref.current.editor;
        fiber = fiber.return;
      }
      return null;
    }
    function findFiberOn(el) {
      for (var i = 0, keys = Object.keys(el); i < keys.length; i++) {
        if (keys[i].indexOf("__reactFiber") === 0) return el[keys[i]];
      }
      return null;
    }
    var editor = null;
    var node = pm;
    while (node && !editor) {
      var f = findFiberOn(node);
      if (f) editor = walkFiber(f);
      node = node.parentElement;
    }
    window.__ed__ = editor;
    return { ok: !!editor };
  })()
`;

async function pm_view_bits(page: any) {
  // Grab the TipTap editor off the React fiber on a .ProseMirror
  // ancestor so we can issue commands directly and inspect state
  // without piping through a complex component API. Source is a raw
  // IIFE string (not an arrow / closure that tsx would compile with
  // ``__name`` wrapping that Playwright's eval sandbox rejects).
  return page.evaluate(EXPOSE_EDITOR_FN);
}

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
    `${BASE}/clients/1/projects/4/chapters/20/files/${FILE_ID}/technical-review`,
    { waitUntil: "domcontentloaded" },
  );

  console.log("Waiting for ProseMirror…");
  await page.waitForSelector(".ProseMirror", { timeout: 300000 });
  await page.waitForTimeout(2500);
  await pm_view_bits(page);
  console.log("ProseMirror ready; editor exposed on window.__ed__");

  // 1. CLEAN STATE — no tracked changes → nav block should NOT render.
  let navVisible = await page.locator('[data-testid="tc-nav"]').count();
  console.log(`[clean] tc-nav blocks on page: ${navVisible}`);
  if (navVisible !== 0) {
    console.log("WARN: nav block appeared on a clean document");
  }

  // 2. INJECT tracked changes: three inserts + two deletes spread
  //    across the first 500 PM positions (trusting that the document
  //    is long enough — any realistic chapter satisfies this).
  //    Pass seeds as plain data (no closures / inline helpers) because
  //    tsx wraps nested arrow functions in ``__name()`` calls that
  //    don't exist in Playwright's page evaluation runtime.
  const seeds = [
    { at: 400, text: "[CHG5-INS] ", type: "ins" },
    { at: 300, text: "[CHG4-DEL] ", type: "del" },
    { at: 200, text: "[CHG3-INS] ", type: "ins" },
    { at: 100, text: "[CHG2-DEL] ", type: "del" },
    { at: 50,  text: "[CHG1-INS] ", type: "ins" },
  ];
  const injected = await page.evaluate((seedData) => {
    const ed = (window as any).__ed__;
    if (!ed) return { error: "no editor" };
    ed.storage.trackChanges.enabled = true;
    ed.storage.trackChanges.author = "ScriptReviewer";
    const schema = ed.schema;
    let applied = 0;
    for (let i = 0; i < seedData.length; i++) {
      const s = seedData[i];
      const mark = schema.marks[s.type];
      if (!mark) continue;
      const attrs = {
        changeId: "test-" + s.type + "-" + s.at,
        author: "ScriptReviewer",
        date: new Date().toISOString(),
      };
      const tr = ed.state.tr;
      const node = schema.text(s.text, [mark.create(attrs)]);
      tr.insert(s.at, node);
      tr.setMeta("preventTrackChanges", true);
      ed.view.dispatch(tr);
      applied++;
    }
    return { seeded: applied };
  }, seeds);
  console.log(`[inject] seeded: ${JSON.stringify(injected)}`);
  await page.waitForTimeout(800);

  // 3. NAV BLOCK — should appear with counter "• / 5".
  const navHtmlBefore = await page.locator('[data-testid="tc-nav"]').innerText().catch(() => "");
  console.log(`[post-inject] tc-nav text: ${JSON.stringify(navHtmlBefore)}`);

  const counterBefore = await page.locator('[data-testid="tc-nav-counter"]').innerText().catch(() => "");
  console.log(`[post-inject] counter: ${JSON.stringify(counterBefore)}`);

  const prevDisabled1 = await page.locator('[data-testid="tc-nav-prev"]').isDisabled();
  const nextDisabled1 = await page.locator('[data-testid="tc-nav-next"]').isDisabled();
  console.log(`[post-inject] prev disabled=${prevDisabled1}  next disabled=${nextDisabled1}`);

  // 4. Walk NEXT 5 times and record the selected range + counter each time.
  const nextResults: any[] = [];
  for (let i = 0; i < 5; i++) {
    await page.locator('[data-testid="tc-nav-next"]').click();
    await page.waitForTimeout(400);
    const sel = await page.evaluate(() => {
      const ed = (window as any).__ed__;
      const sel = ed.state.selection;
      const text = ed.state.doc.textBetween(sel.from, sel.to);
      return {
        from: sel.from,
        to: sel.to,
        text,
      };
    });
    const counter = await page.locator('[data-testid="tc-nav-counter"]').innerText().catch(() => "");
    nextResults.push({ click: i + 1, counter, sel });
  }
  console.log("[next x5]");
  for (const r of nextResults) console.log(` ${JSON.stringify(r)}`);

  // 5. At the end, Next should now be DISABLED.
  const nextDisabledAtEnd = await page.locator('[data-testid="tc-nav-next"]').isDisabled();
  console.log(`[at last] next disabled=${nextDisabledAtEnd}`);

  // 6. Diagnostic: dump prev button state + nav HTML.
  const prevDiag = await page.evaluate(`
    (function() {
      var btn = document.querySelector('[data-testid="tc-nav-prev"]');
      var next = document.querySelector('[data-testid="tc-nav-next"]');
      var counter = document.querySelector('[data-testid="tc-nav-counter"]');
      return {
        prevDisabled: btn && btn.disabled,
        nextDisabled: next && next.disabled,
        counterText: counter && counter.textContent,
        prevAttr: btn && btn.outerHTML.slice(0, 200)
      };
    })()
  `);
  console.log("[diag pre-prev]", JSON.stringify(prevDiag));

  // 6. Walk PREV 5 times.
  const prevResults: any[] = [];
  for (let i = 0; i < 5; i++) {
    const disabledNow = await page.locator('[data-testid="tc-nav-prev"]').isDisabled();
    if (disabledNow) {
      console.log(`[prev click ${i + 1}] button disabled; breaking loop`);
      break;
    }
    await page.locator('[data-testid="tc-nav-prev"]').click();
    await page.waitForTimeout(400);
    const sel = await page.evaluate(() => {
      const ed = (window as any).__ed__;
      const sel = ed.state.selection;
      return {
        from: sel.from,
        to: sel.to,
        text: ed.state.doc.textBetween(sel.from, sel.to),
      };
    });
    const counter = await page.locator('[data-testid="tc-nav-counter"]').innerText().catch(() => "");
    prevResults.push({ click: i + 1, counter, sel });
  }
  console.log("[prev x5]");
  for (const r of prevResults) console.log(` ${JSON.stringify(r)}`);

  // 7. At the start, Prev should now be DISABLED.
  const prevDisabledAtStart = await page.locator('[data-testid="tc-nav-prev"]').isDisabled();
  console.log(`[at first] prev disabled=${prevDisabledAtStart}`);

  // 8. Accept the current change via editor command and verify the
  //    counter / disable states reconcile.
  const acceptResult = await page.evaluate(() => {
    const ed = (window as any).__ed__;
    const sel = ed.state.selection;
    ed.commands.acceptChange(sel.from);
    return { from: sel.from };
  });
  await page.waitForTimeout(500);
  const counterAfterAccept = await page.locator('[data-testid="tc-nav-counter"]').innerText().catch(() => "");
  const navAfterAccept = await page.locator('[data-testid="tc-nav"]').innerText().catch(() => "");
  console.log(`[post-accept] counter=${JSON.stringify(counterAfterAccept)} nav=${JSON.stringify(navAfterAccept)}`);
  console.log(`[post-accept] acceptResult=${JSON.stringify(acceptResult)}`);

  await page.screenshot({ path: "/tmp/tc_nav.png", fullPage: false });
  console.log("screenshot: /tmp/tc_nav.png");

  // ─── Pass/fail summary ───────────────────────────────────────────
  const errors: string[] = [];
  if (!counterBefore.includes("/ 5")) errors.push(`post-inject counter wrong: ${counterBefore}`);
  if (prevDisabled1) errors.push("prev should NOT be disabled before any navigation");
  if (nextDisabled1) errors.push("next should NOT be disabled before any navigation");

  // Document-order check: nextResults[i+1].sel.from should be greater than nextResults[i].sel.from
  for (let i = 1; i < nextResults.length; i++) {
    if (nextResults[i].sel.from <= nextResults[i - 1].sel.from) {
      errors.push(
        `Next click ${i + 1} did not advance document position ` +
        `(${nextResults[i - 1].sel.from} → ${nextResults[i].sel.from})`,
      );
    }
  }
  if (!nextDisabledAtEnd) errors.push("next should be disabled at last change");
  for (let i = 1; i < prevResults.length; i++) {
    if (prevResults[i].sel.from >= prevResults[i - 1].sel.from) {
      errors.push(
        `Prev click ${i + 1} did not move backwards ` +
        `(${prevResults[i - 1].sel.from} → ${prevResults[i].sel.from})`,
      );
    }
  }
  if (!prevDisabledAtStart) errors.push("prev should be disabled at first change");

  if (errors.length === 0) {
    console.log("\nALL PASSED ✓");
  } else {
    console.log(`\nFAILED: ${errors.length} errors`);
    for (const e of errors) console.log(`  - ${e}`);
  }

  await browser.close();
  process.exit(errors.length === 0 ? 0 : 1);
})();

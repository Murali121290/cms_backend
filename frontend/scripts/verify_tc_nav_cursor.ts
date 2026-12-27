/**
 * Live-browser verification of cursor-relative Track Changes navigation.
 *
 * Previous impl stored a "last visited" change id and walked relative
 * to it, so clicking in the editor between navigations silently broke
 * the user's expectation that Next / Prev step relative to CURSOR.
 *
 * This probe:
 *   1. Injects 5 known tracked changes into the live document.
 *   2. For each of 5 "manual cursor placements" in between changes,
 *      verifies that Next jumps to the correct cursor-relative change
 *      AND Prev jumps to the correct cursor-relative change.
 *   3. Verifies "we're inside change #3" → Next jumps to #4 and Prev
 *      jumps to #2 (NOT to #3 itself).
 *   4. Verifies disable states at both document boundaries.
 */
import { chromium } from "playwright";

const BASE = "http://localhost:8085";
const FILE_ID = Number(process.env.TRACE_FILE ?? "545");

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
  await page.waitForTimeout(3000);
  await page.evaluate(EXPOSE_EDITOR_FN);

  // Seed 5 insertions at known positions.
  const seeds = [
    { at: 400, text: "[C5-INS] ", type: "ins" },
    { at: 300, text: "[C4-INS] ", type: "ins" },
    { at: 200, text: "[C3-INS] ", type: "ins" },
    { at: 100, text: "[C2-INS] ", type: "ins" },
    { at:  50, text: "[C1-INS] ", type: "ins" },
  ];
  await page.evaluate((seedData) => {
    const ed = (window as any).__ed__;
    if (!ed) return;
    ed.storage.trackChanges.enabled = true;
    ed.storage.trackChanges.author = "ProbeAuthor";
    const schema = ed.schema;
    for (let i = 0; i < seedData.length; i++) {
      const s = seedData[i];
      const attrs = {
        changeId: "probe-" + s.type + "-" + s.at,
        author: "ProbeAuthor",
        date: new Date().toISOString(),
      };
      const tr = ed.state.tr;
      const node = schema.text(s.text, [schema.marks[s.type].create(attrs)]);
      tr.insert(s.at, node);
      tr.setMeta("preventTrackChanges", true);
      ed.view.dispatch(tr);
    }
  }, seeds);
  await page.waitForTimeout(500);

  // Discover actual injected change positions (after cumulative shifts).
  const injected = await page.evaluate(() => {
    const ed = (window as any).__ed__;
    const changes: any[] = [];
    ed.state.doc.descendants((node: any, pos: number) => {
      if (!node.isText) return true;
      const ins = node.marks.find((m: any) => m.type.name === "ins");
      const del = node.marks.find((m: any) => m.type.name === "del");
      const mark = ins || del;
      if (mark && String(mark.attrs.changeId || "").startsWith("probe-")) {
        changes.push({
          from: pos,
          to: pos + node.nodeSize,
          changeId: mark.attrs.changeId,
          text: node.text,
        });
      }
      return false;
    });
    return changes.sort((a, b) => a.from - b.from);
  });
  console.log(`Injected positions (document-order):`);
  for (const c of injected) {
    console.log(`  ${c.changeId}  [${c.from}:${c.to}]  text=${JSON.stringify(c.text)}`);
  }

  // Helpers.
  async function setCursor(pos: number) {
    await page.evaluate((p) => {
      const ed = (window as any).__ed__;
      const tr = ed.state.tr.setSelection(
        (window as any).ProseMirrorState
          ? new (window as any).ProseMirrorState.TextSelection(ed.state.doc.resolve(p))
          : ed.state.selection.constructor.create(ed.state.doc, p),
      );
      ed.view.dispatch(tr);
    }, pos);
    await page.waitForTimeout(200);
  }
  async function readState() {
    return page.evaluate(() => {
      const ed = (window as any).__ed__;
      const sel = ed.state.selection;
      const prev = document.querySelector('[data-testid="tc-nav-prev"]') as HTMLButtonElement;
      const next = document.querySelector('[data-testid="tc-nav-next"]') as HTMLButtonElement;
      const counter = document.querySelector('[data-testid="tc-nav-counter"]') as HTMLElement;
      return {
        selFrom: sel.from, selTo: sel.to,
        prevDisabled: prev?.disabled,
        nextDisabled: next?.disabled,
        counter: counter?.textContent,
      };
    });
  }
  async function readSelectionAfterNav() {
    return page.evaluate(() => {
      const ed = (window as any).__ed__;
      const sel = ed.state.selection;
      return {
        from: sel.from, to: sel.to,
        text: ed.state.doc.textBetween(sel.from, sel.to),
      };
    });
  }

  const errors: string[] = [];
  function assert(cond: boolean, msg: string) {
    console.log((cond ? "  OK   " : "  FAIL ") + msg);
    if (!cond) errors.push(msg);
  }

  // ─── Test 1: cursor BEFORE all changes → Next = C1, Prev disabled ───
  console.log("\nTest 1: cursor BEFORE all changes");
  await setCursor(2);
  let s = await readState();
  console.log(`  state ${JSON.stringify(s)}`);
  assert(s.prevDisabled === true,  "prev disabled when cursor is before every change");
  assert(s.nextDisabled === false, "next enabled when there is at least one change after cursor");
  assert(s.counter === `— of ${injected.length}`,
         `counter shows "— of N" when cursor is outside every change (got ${s.counter})`);
  await page.locator('[data-testid="tc-nav-next"]').click();
  await page.waitForTimeout(300);
  let nav = await readSelectionAfterNav();
  console.log(`  after Next: ${JSON.stringify(nav)}`);
  assert(nav.text === injected[0].text, `Next from BOS lands on C1 (${JSON.stringify(nav.text)} === ${JSON.stringify(injected[0].text)})`);
  s = await readState();
  assert(s.counter === `1 of ${injected.length}`,
         `counter reflects we are now on C1 (got ${s.counter})`);

  // ─── Test 2: inside C3 → Next = C4, Prev = C2 ───
  console.log("\nTest 2: cursor inside C3");
  await setCursor(injected[2].from + 1);   // mid-span inside C3
  s = await readState();
  console.log(`  state ${JSON.stringify(s)}`);
  assert(s.counter === `3 of ${injected.length}`,
         `counter shows 3 when cursor is inside C3 (got ${s.counter})`);
  assert(s.prevDisabled === false, "prev enabled from C3 (C1, C2 before)");
  assert(s.nextDisabled === false, "next enabled from C3 (C4, C5 after)");
  await page.locator('[data-testid="tc-nav-next"]').click();
  await page.waitForTimeout(300);
  nav = await readSelectionAfterNav();
  console.log(`  after Next: ${JSON.stringify(nav)}`);
  assert(nav.text === injected[3].text, `Next from C3 lands on C4`);
  await setCursor(injected[2].from + 1);   // back to C3
  await page.waitForTimeout(100);
  await page.locator('[data-testid="tc-nav-prev"]').click();
  await page.waitForTimeout(300);
  nav = await readSelectionAfterNav();
  console.log(`  after Prev: ${JSON.stringify(nav)}`);
  assert(nav.text === injected[1].text, `Prev from C3 lands on C2`);

  // ─── Test 3: cursor BETWEEN C2 and C3 → Next = C3, Prev = C2 ───
  console.log("\nTest 3: cursor between C2 and C3");
  const midPos = Math.floor((injected[1].to + injected[2].from) / 2);
  await setCursor(midPos);
  s = await readState();
  console.log(`  state ${JSON.stringify(s)}`);
  assert(s.counter === `— of ${injected.length}`,
         `counter shows "— of N" between changes (got ${s.counter})`);
  await page.locator('[data-testid="tc-nav-next"]').click();
  await page.waitForTimeout(300);
  nav = await readSelectionAfterNav();
  assert(nav.text === injected[2].text, `Next from between-C2-and-C3 lands on C3`);
  await setCursor(midPos);
  await page.waitForTimeout(100);
  await page.locator('[data-testid="tc-nav-prev"]').click();
  await page.waitForTimeout(300);
  nav = await readSelectionAfterNav();
  assert(nav.text === injected[1].text, `Prev from between-C2-and-C3 lands on C2`);

  // ─── Test 4: cursor AFTER all changes → Prev = C5, Next disabled ───
  console.log("\nTest 4: cursor AFTER all changes");
  await setCursor(injected[injected.length - 1].to + 100);
  s = await readState();
  console.log(`  state ${JSON.stringify(s)}`);
  assert(s.prevDisabled === false, "prev enabled when there is at least one change before cursor");
  assert(s.nextDisabled === true,  "next disabled when cursor is after every change");
  await page.locator('[data-testid="tc-nav-prev"]').click();
  await page.waitForTimeout(300);
  nav = await readSelectionAfterNav();
  assert(nav.text === injected[injected.length - 1].text, `Prev from EOS lands on last change (C5)`);

  // ─── Test 5: at FIRST change → Prev disabled ───
  console.log("\nTest 5: cursor inside C1");
  await setCursor(injected[0].from + 1);
  s = await readState();
  assert(s.prevDisabled === true,  "prev disabled when sitting on first change");
  assert(s.nextDisabled === false, "next enabled from first change");
  assert(s.counter === `1 of ${injected.length}`,
         `counter shows 1 inside C1 (got ${s.counter})`);

  // ─── Test 6: at LAST change → Next disabled ───
  console.log("\nTest 6: cursor inside C5");
  await setCursor(injected[injected.length - 1].from + 1);
  s = await readState();
  assert(s.prevDisabled === false, "prev enabled from last change");
  assert(s.nextDisabled === true,  "next disabled when sitting on last change");
  assert(s.counter === `${injected.length} of ${injected.length}`,
         `counter shows N/N inside last change (got ${s.counter})`);

  // ─── Final summary ───
  console.log();
  if (errors.length === 0) {
    console.log("ALL PASSED ✓");
  } else {
    console.log(`FAILED: ${errors.length} checks`);
    for (const e of errors) console.log(`  - ${e}`);
  }

  await page.screenshot({ path: "/tmp/tc_nav_cursor.png", fullPage: false });
  await browser.close();
  process.exit(errors.length === 0 ? 0 : 1);
})();

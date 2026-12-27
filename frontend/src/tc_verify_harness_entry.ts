/**
 * Live-browser verification harness for the Track Changes overlap /
 * adjacency fix. Served by Vite at /tc_verify_harness.html, this page
 * mounts the ACTUAL TrackChanges extension against TipTap in a real
 * browser (not jsdom), exercises accept/reject on each failure mode
 * and reports PASS / FAIL inline + on window.__tcVerifyResults__ so
 * a Playwright probe can read the outcome without screen parsing.
 */
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges } from "@/features/editor/TrackChanges";

interface Scenario {
  name: string;
  html: string;
  action: "acceptAll" | "rejectAll";
  expectedPlain: string;
  forbid?: string[]; // substrings that would signal leftover fragments
}

const SCENARIOS: Scenario[] = [
  {
    name: "Case 1 Accept  ora<del>l.</del>  →  ora",
    html: "<p>ora<del>l.</del></p>",
    action: "acceptAll",
    expectedPlain: "ora",
    forbid: ["l."],
  },
  {
    name: "Case 1 Reject  ora<del>l.</del>  →  oral.",
    html: "<p>ora<del>l.</del></p>",
    action: "rejectAll",
    expectedPlain: "oral.",
  },
  {
    name: "Canonical replace Accept  <del>Escherichia coli</del><ins>C</ins>  →  C",
    html: '<p><del data-change-id="a1">Escherichia coli</del><ins data-change-id="a2">C</ins></p>',
    action: "acceptAll",
    expectedPlain: "C",
    forbid: ["Escherichia", "oli"],
  },
  {
    name: "Canonical replace Reject  <del>Escherichia coli</del><ins>C</ins>  →  Escherichia coli",
    html: '<p><del data-change-id="b1">Escherichia coli</del><ins data-change-id="b2">C</ins></p>',
    action: "rejectAll",
    expectedPlain: "Escherichia coli",
    forbid: ["coliC", "Cc"],
  },
  {
    name: "Ingested malformed Accept  Escherichia <ins>C</ins><del>Escherichia coli</del>",
    html: '<p>Escherichia <ins data-change-id="c1">C</ins><del data-change-id="c2">Escherichia coli</del></p>',
    action: "acceptAll",
    expectedPlain: "Escherichia C",
    forbid: ["oli"],
  },
  {
    name: "Ingested malformed Reject  (no stray colioli / Ccoli)",
    html: '<p>Escherichia <ins data-change-id="d1">C</ins><del data-change-id="d2">Escherichia coli</del></p>',
    action: "rejectAll",
    expectedPlain: "Escherichia Escherichia coli",
    forbid: ["colioli", "Ccoli"],
  },
  {
    name: "Partial-word replace Reject  Escherichia <ins>C</ins><del>c</del>oli  →  Escherichia coli",
    html: '<p>Escherichia <ins data-change-id="e1">C</ins><del data-change-id="e2">c</del>oli</p>',
    action: "rejectAll",
    expectedPlain: "Escherichia coli",
  },
  {
    name: "Overlap on same chars Accept  foo <ins><del>bar</del></ins> baz  →  foo  baz",
    html: '<p>foo <ins data-change-id="f1"><del data-change-id="f2">bar</del></ins> baz</p>',
    action: "acceptAll",
    expectedPlain: "foo  baz",
    forbid: ["bar"],
  },
  {
    name: "Adjacent independent runs Accept  →  alphaYYbeta",
    html:
      '<p>alpha<del data-change-id="g1">XX</del>' +
      '<ins data-change-id="g2">YY</ins>beta' +
      '<del data-change-id="g3">ZZ</del></p>',
    action: "acceptAll",
    expectedPlain: "alphaYYbeta",
  },
];

interface Result {
  name: string;
  pass: boolean;
  want: string;
  got: string;
  html: string;
  forbidHit: string[];
}

const hostRoot = document.getElementById("host-root")!;
const results = document.getElementById("results")!;
const collected: Result[] = [];

for (const sc of SCENARIOS) {
  const host = document.createElement("div");
  host.className = "host";
  hostRoot.appendChild(host);
  const editor = new Editor({
    element: host,
    extensions: [TrackChanges, StarterKit.configure({ history: false })],
    content: sc.html,
  });
  try {
    if (sc.action === "acceptAll") editor.commands.acceptAllChanges();
    else editor.commands.rejectAllChanges();
    const outHtml = editor.getHTML();
    const outText = outHtml.replace(/<[^>]+>/g, "");
    const forbidHit = (sc.forbid ?? []).filter((s) => outText.includes(s));
    const pass = outText === sc.expectedPlain && forbidHit.length === 0;
    const row: Result = { name: sc.name, pass, want: sc.expectedPlain, got: outText, html: outHtml, forbidHit };
    collected.push(row);
    const node = document.createElement("div");
    node.className = `case ${pass ? "pass" : "fail"}`;
    node.innerHTML =
      `<b>${pass ? "PASS" : "FAIL"}</b> — ${escape(sc.name)}<br>` +
      `<pre>input : ${escape(sc.html)}\naction: ${sc.action}\nwant  : ${escape(sc.expectedPlain)}\ngot   : ${escape(outText)}\nhtml  : ${escape(outHtml)}` +
      (forbidHit.length ? `\nforbid: ${escape(forbidHit.join(", "))}` : "") +
      `</pre>`;
    results.appendChild(node);
  } finally {
    editor.destroy();
    host.remove();
  }
}

(window as any).__tcVerifyResults__ = collected;
const failed = collected.filter((r) => !r.pass).length;
const summary = document.createElement("div");
summary.id = "summary";
summary.innerHTML = `<h4>${failed === 0 ? "ALL PASSED ✓" : `FAILED: ${failed}/${collected.length}`}</h4>`;
results.prepend(summary);

function escape(s: string): string {
  return s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c] as string));
}

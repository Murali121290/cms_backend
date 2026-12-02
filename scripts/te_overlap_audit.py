"""Audit: when two Technical Edit findings overlap, is one of them silently dropped?

Runs every detector with every checklist rule on over a corpus (test fixtures + generated
quantity sentences), compares the raw findings with what ``resolve_finding_overlaps``
keeps, and classes each removed finding:

  combined   its rule rides as a step on the finding that covers it (quantity / unit)
  duplicate  the same rule (a broad detector refined by a specific one)
  dropped    a DIFFERENT rule lost: the case this audit exists to catch

Writes docs/te_rule_overlap_matrix.md and returns the dropped pairs (non-zero exit when
any exist), so CI can guard new rules.

    python scripts/te_overlap_audit.py [--docx path ...] [--out docs/te_rule_overlap_matrix.md]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app" / "processing")]

from manuscript_core import analyzer  # noqa: E402
from manuscript_core.extractor import Segment, build_segment_mask, extract_segments  # noqa: E402

GENERATED = [
    "approximately 6-7% used it; rates were low (6- 7%) overall; 25-30 percent; 25 % to 30 %",
    "doses of 10 mg-20 mg and 10–20 mg and 5 to 10 mg; 3 to 5 hours (3 to 5 years) and 3 to 5 patients",
    "stored at 15 °C to 20 °C or 15°C-20°C; BP of 130-140 mmHg and 120 mm Hg",
    "a blood volume of 85 milliliters per kilogram; 80 mL per kg; 60 per minute; 60/min; 6 mg/hr",
    "more than 5 visits; >65 years; ~10 events (>5 per year); less than 0.5 mg; .5 to .7 mg",
    "There were five groups. 4 patients were transferred. Nine were excluded in 2010-2012.",
    "development are ( a) the effects, and b) the influence; (1) first and (2) second; 1) one and 2) two",
    "The CDC (2020) indicates; see Ch 9 and Chapter 4; Figure 2-3 and Table 1.1 show it.",
    "The result was significant (p = .03) and P < .001 with r = 0.45 and 1.2E5 per well.",
]


def _segments(docx_paths: list[Path]) -> list[Segment]:
    segs: list[Segment] = []
    for i, text in enumerate(GENERATED):
        segs.append(Segment(chapter_index=0, chapter_name="generated", source="body", para_index=i, text=text,
                            mask=build_segment_mask(text), region="body"))
    for n, path in enumerate(docx_paths, start=1):
        try:
            segs.extend(extract_segments(str(path), chapter_index=n, chapter_name=path.stem))
        except Exception as exc:  # a fixture that is not a manuscript
            print(f"skip {path.name}: {exc}", file=sys.stderr)
    return segs


# Intended refinements: a broad detector's hit inside a more specific construction that its
# own rule handles ("<" in "P < .01" is statistics, "11th" in "11th edition" is the edition
# style, "mm" in "mmHg" is the pressure unit, "15" in "15/10/2026" is a date).
REFINED = (
    ("cmp_", "stat_"), ("num_", "stat_"), ("ordinal_", "edition_title"), ("ordinal_", "century_"),
    ("num_", "date_"), ("num_", "fraction_"), ("range_", "fraction_"), ("num_", "ref_"), ("num_", "cap_"),
    ("unit_", "pressure_unit"), ("num_", "time_"), ("num_", "ampm_"), ("num_", "series_"),
    ("unit_mcg", "greek_"), ("thousands_", "date_"), ("per_word", "latin_"), ("currency_", "abbrev_"),
    ("ref_section", "date_"), ("abbrev_body", "caps_after_colon"),
)


def _refined(lost_id: str, kept_id: str) -> bool:
    return any(lost_id.startswith(a) and kept_id.startswith(b) for a, b in REFINED)


def _rules_of(f) -> set[int]:
    return set(f.ce_rule_nos or ([f.ce_rule_no] if f.ce_rule_no else []))


def audit(docx_paths: list[Path]) -> tuple[dict, list[dict]]:
    real_resolve = analyzer.resolve_finding_overlaps
    matrix: dict[tuple, Counter] = defaultdict(Counter)
    examples: dict[tuple, str] = {}
    dropped: list[dict] = []
    for seg in _segments(docx_paths):
        analyzer.resolve_finding_overlaps = lambda fs: fs  # raw: every detector's finding
        try:
            raw = analyzer._run_all_rules(seg)
        finally:
            analyzer.resolve_finding_overlaps = real_resolve
        kept = real_resolve(list(raw))
        kept_ids = {id(f) for f in kept}
        for f in raw:
            if id(f) in kept_ids or not f.ce_rule_no:
                continue
            over = [k for k in kept if k.para_index == f.para_index
                    and k.match_start < f.match_end and f.match_start < k.match_end]
            if not over:
                continue
            # A removed finding is explained by the BEST kept finding over it: a combined finding
            # carrying its rule, a duplicate of the same rule, or an intended refinement. Only
            # when none explains it is it a real loss.
            ranked = []
            for k in over:
                if not k.ce_rule_no:
                    continue
                if f.ce_rule_no in _rules_of(k):
                    kind = "combined" if len(_rules_of(k)) > 1 else "duplicate"
                elif _refined(f.rule_id, k.rule_id):
                    kind = "refined"
                else:
                    kind = "dropped"
                ranked.append((("combined", "duplicate", "refined", "dropped").index(kind), kind, k))
            if not ranked:
                continue
            _, kind, k = min(ranked, key=lambda t: t[0])
            key = (f.ce_rule_no, k.ce_rule_no)
            matrix[key][kind] += 1
            examples.setdefault(key + (kind,), f"{f.surface!r} ({f.rule_id}) under {k.surface!r} ({k.rule_id})")
            if kind == "dropped":
                dropped.append({"lost": f.rule_id, "lost_rule": f.ce_rule_no, "kept": k.rule_id,
                                "kept_rule": k.ce_rule_no, "text": seg.text[max(0, f.match_start - 20):f.match_end + 20]})
    return {"matrix": matrix, "examples": examples}, dropped


def write_markdown(result: dict, dropped: list[dict], out: Path) -> None:
    lines = ["# Technical Edit rule overlap matrix", "",
             "Generated by `scripts/te_overlap_audit.py`. A row is a pair of checklist rules whose findings",
             "overlapped; **dropped** must stay 0 (a different rule lost its finding).", "",
             "| Removed rule | Kept rule | combined | duplicate | refined | dropped | example |", "|---|---|---|---|---|---|---|"]
    for (lost, kept), c in sorted(result["matrix"].items()):
        kind = "dropped" if c["dropped"] else ("combined" if c["combined"] else ("refined" if c["refined"] else "duplicate"))
        ex = result["examples"].get((lost, kept, kind), "").replace("|", "\\|")
        lines.append(f"| R{lost} | R{kept} | {c['combined']} | {c['duplicate']} | {c['refined']} | {c['dropped']} | {ex} |")
    lines += ["", f"Dropped pairs: {len(dropped)}"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--docx", nargs="*", default=None)
    ap.add_argument("--out", default=str(ROOT / "docs" / "te_rule_overlap_matrix.md"))
    args = ap.parse_args()
    paths = [Path(p) for p in args.docx] if args.docx is not None else sorted((ROOT / "tests" / "fixtures").glob("*.docx"))
    result, dropped = audit(paths)
    write_markdown(result, dropped, Path(args.out))
    for d in dropped[:40]:
        print(f"DROPPED R{d['lost_rule']} {d['lost']} under R{d['kept_rule']} {d['kept']}: …{d['text']}…")
    print(f"{len(result['matrix'])} rule pairs overlapped; {len(dropped)} dropped. Matrix: {args.out}")
    return 1 if dropped else 0


if __name__ == "__main__":
    raise SystemExit(main())

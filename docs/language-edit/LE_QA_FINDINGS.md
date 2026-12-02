# Language Editor — QA findings report

Source: `Ninja Inkflow_LE module_1.xlsx` (27 issues, evaluators Bhami,
Annapurna, Sumathi).

This document closes out investigation + remediation for every row in that
QA pass. Each item below is tagged with its outcome:

- **FIX** — real bug in current code, fix landed in this branch.
- **GUARD** — current code is correct; regression tests added to lock
  behaviour so it can't silently break.
- **UX** — frontend / ergonomics item, not covered by this backend pass.
- **NEED REPRO** — QA description too vague to verify without the original
  chapter DOCX.

---

## Summary by group

| Group | Issues | Outcome |
|---|---|---|
| **B** Article `a` / `an` (#5, #8, #9, #10) | 4 | **GUARD** — current rule uses a whitelist, none of the 4 QA cases fire. 18 regression tests in `tests/test_article_a_an_rule.py`. |
| **C** Word segmentation (#6, #7) | 2 | **GUARD** — all 420 workbook rules + `run_article_rules` correctly use `\b`. 14 regression tests in `tests/test_word_segmentation_rules.py`. |
| **E** Heading punctuation (#11, #12) | 2 | **FIX** — `is_heading_style()` extended to recognise LWW / Elsevier / Wolters Kluwer heading conventions (`A-Head`, `Subhead`, `Section Title`, `LWW Head 1`, `SH1`, `A2`, …). 68 regression tests in `tests/test_heading_detection_publisher_styles.py`. |
| **A** Abbreviations (#1, #2, #4, #13, #14, #15, #16, #17, #18, #19) | 10 | Mixed — see §A below. |
| **D** Proper-noun capitalisation (#3) | 1 | **FIX** — AB14 extended with `_flanked_by_titlecased_words` so `Cancer` inside body-text `National Cancer Institute` (and similar) is no longer lowercased. 19 regression tests in `tests/test_proper_noun_capitalization.py`. |
| **F** Spell-check (#20, #21) | 2 | #20 **GUARD** (10 tests in `tests/test_double_word_rule.py`), #21 **UX** (F7 shortcut). |
| **G** Frontend / UX (#22–27) | 6 | **UX** — see §G below. |
| **Totals** | 27 | 2 fixes, 4 guarded groups, 1 UX bucket, open-item list below. |

Backend test suite: **165 LE regression tests passing**.

---

## §A Abbreviations detail

| # | Reporter description | Outcome |
|---|---|---|
| **#1** | First occurrence missed in Learning Objective (`erectile dysfunction (ED)`, Jensen ch021). | **NEED REPRO** — AB01 scans every non-excluded body paragraph; whether a Learning Objective paragraph is excluded depends on its style name / boundary tagging in the specific DOCX. Share the chapter and I can diagnose. |
| **#2** | Suggested removing `(CDC, 2024a)` from `Centers for Disease Control and Prevention (CDC, 2024a)`. | **NEED REPRO** — citation parentheticals are already protected via `_find_citation_parenthetical_spans`. Possible AB02 interaction (expansion-after-definition) if `CDC` was defined earlier. Chapter required to confirm. |
| **#4** | `IT` inside `priority` → `Information Technology`. | **GUARD** — `_find_abbreviation_occurrences` is case-sensitive + `\b`-bounded; cannot produce this. Likely MS Word / OnlyOffice built-in grammar. 11 regression tests in `tests/test_abbreviation_substring_safety.py`. |
| **#13, #15** | Right-panel information not clear for quick review. | **UX** — see §G. |
| **#14, #16, #17** | Incorrect abbreviation identification (no specific example). | **NEED REPRO** — too vague to diagnose without the chapter. |
| **#18** | Non-abbreviated terms being identified for fixing abbreviations. | **NEED REPRO** — likely related to #14/#16/#17. |
| **#19** | Final dot of `U.S.` not visible under green highlight; `U.S..` appears after amendment. | Backend offsets are correct (AB13 span includes trailing period, suggestion replace produces no double-dot). **UX** — frontend span-rendering bug suspected. 25 regression tests on backend offsets in `tests/test_abbreviation_substring_safety.py`. |

---

## §G Frontend / UX backlog

Not covered by this backend pass. Each item is a distinct frontend ticket.

| # | Description | Likely area |
|---|---|---|
| **#13 / #15** | Right-hand abbreviation panel information not clear for quick review. | `frontend/src/features/language_edit/AbbreviationGroupCard.tsx` — redesign info density. |
| **#19 UI** | Final dot of `U.S.` invisible under green highlight; extra dot after accept. | Finding-span highlight rendering + accept logic — likely an off-by-one in the span/offset math on the frontend side. |
| **#21** | F7 shortcut to re-set language and re-run spell + grammar (Word parity). | Keyboard handler + API call wiring. |
| **#22** | Overlap of colours (green and highlight). | Decoration CSS layering. |
| **#23** | After correction via right panel, the correction location is not auto-scrolled back into view. | Editor scroll-into-view on finding accept. |
| **#24** | Inclusive-language items: cannot edit, cannot view the guideline. | Inclusive-language card lacks edit affordance + guideline modal. |
| **#25** | Movable ribbon would help. | Draggable toolbar. |
| **#26** | After saving the document, every paragraph gets tracked (unwanted). | Track-changes write-back must only diff changed runs, not stamp every run. |
| **#27** | Undo option must be re-checked. | Editor undo stack needs regression coverage against finding accept / reject. |

---

## §B–D–E Changed files on backend

```
M  app/processing/language_editing/docx_io.py          (Group E — publisher heading styles)
M  app/processing/language_editing/abbreviations.py    (Group D — body-text proper-noun protection)
A  tests/test_article_a_an_rule.py                     (Group B)
A  tests/test_word_segmentation_rules.py               (Group C)
A  tests/test_heading_detection_publisher_styles.py    (Group E)
A  tests/test_abbreviation_substring_safety.py         (Group A #4, #19)
A  tests/test_proper_noun_capitalization.py            (Group D)
A  tests/test_double_word_rule.py                      (Group F #20)
A  docs/language-edit/LE_QA_FINDINGS.md                (this file)
```

---

## Suggested next steps

1. **Share the Jensen chapters** (`ch018.docx`, `ch021.docx`) so Group A
   NEED-REPRO items can be diagnosed against our code specifically.
2. **Separate frontend sprint** for Group G — none of these are blocked
   by backend work.
3. **If the mystery suggestions in Groups B / C / A#4 originated in MS
   Word or OnlyOffice**, consider disabling those editors' native grammar
   checker on the LE page so operators don't attribute third-party
   suggestions to our tool.

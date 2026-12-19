"""One-off importer for the Genus-Species validation workbook.

Reads ``Genus_species_database.xlsx`` and writes the dataset to
``app/processing/language_editing/config/profiles/genus_species.json`` in
the shape the runtime loader expects. Not called from server code — run
manually whenever the workbook is refreshed:

    python scripts/import_genus_species_workbook.py \
        --xlsx /path/to/Genus_species_database.xlsx \
        --out  app/processing/language_editing/config/profiles/genus_species.json

The runtime module (``genus_species.py``) owns the detection logic; this
script only normalises the Excel rows. Preserves every organism
verbatim — no hardcoded entries, no manual edits.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import openpyxl


_ORGANISM_SHEET = "Genus-species list"
_NOTES_SHEET = "Copyediting notes"

# Expected column headers on the organism sheet. Mismatches are a hard
# error — a silent column rename would mean the runtime loads all 113
# rows with None in the key field and matches zero organisms at runtime.
_ORGANISM_COLS = (
    "Microorganism group",
    "Expanded scientific name (Genus species)",
    "Abbreviated form",
)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _read_organism_sheet(ws) -> list[dict[str, str]]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise SystemExit(f"{ws.title}: empty sheet")
    header = tuple(_cell(c) for c in rows[0])
    missing = [h for h in _ORGANISM_COLS if h not in header]
    if missing:
        raise SystemExit(
            f"{ws.title}: missing expected columns {missing} (got {header})"
        )
    idx = {h: header.index(h) for h in _ORGANISM_COLS}
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        if not row or all(c in (None, "") for c in row):
            continue
        full = _cell(row[idx["Expanded scientific name (Genus species)"]])
        if not full:
            continue
        abbr = _cell(row[idx["Abbreviated form"]])
        group = _cell(row[idx["Microorganism group"]])
        parts = full.split()
        if len(parts) < 2:
            # A single-word entry is not a binomial; skip rather than
            # invent a species epithet.
            continue
        out.append({
            "group": group,
            "full": full,
            "genus": parts[0],
            "species": " ".join(parts[1:]),
            "abbreviation": abbr,
        })
    return out


def _read_notes_sheet(ws) -> list[str]:
    out: list[str] = []
    for row in ws.iter_rows(values_only=True):
        if not row:
            continue
        for cell in row:
            text = _cell(cell)
            if text:
                out.append(text)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xlsx", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()

    wb = openpyxl.load_workbook(args.xlsx, data_only=True)
    if _ORGANISM_SHEET not in wb.sheetnames:
        raise SystemExit(
            f"{args.xlsx}: missing sheet {_ORGANISM_SHEET!r}; found "
            f"{wb.sheetnames}"
        )
    organisms = _read_organism_sheet(wb[_ORGANISM_SHEET])
    if not organisms:
        raise SystemExit("No organisms parsed; aborting.")
    notes = (
        _read_notes_sheet(wb[_NOTES_SHEET])
        if _NOTES_SHEET in wb.sheetnames else []
    )

    # Preserve admin-owned extensions across re-imports: taxonomic
    # synonyms (populated from an authoritative source outside the
    # workbook) and per-journal style overrides. The workbook itself
    # carries none of these — wiping them on each import would discard
    # curated editorial content.
    preserved: dict[str, Any] = {
        "taxonomic_synonyms": {},
        "journal_styles": {},
    }
    if args.out.exists():
        try:
            with open(args.out, encoding="utf-8") as f:
                existing = json.load(f)
            for key in preserved:
                if isinstance(existing.get(key), dict):
                    preserved[key] = existing[key]
        except (OSError, ValueError):
            pass

    payload = {
        "source_workbook": args.xlsx.name,
        "organisms": organisms,
        "notes": notes,
        **preserved,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(
        f"Wrote {len(organisms)} organisms + {len(notes)} notes to {args.out}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

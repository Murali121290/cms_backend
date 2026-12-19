"""Fill stage groups and project types from a client's stage workbook (e.g. Springer_Workflow stages.xlsx).

Each sheet has the columns Stage Group · Stages · Stage owners · TAT. The workbook's main sheet gives the
Stage Master default group of each stage; another sheet's group is saved on that sheet's workflow only where
it differs from the default (shared stages such as SPC-Job Initiation sit in different groups per workflow).

Safety:
  * dry run by default: prints what would change, writes nothing (``--apply`` to save);
  * only fills empty values: a stage or workflow row that already has a group is reported, never changed;
  * project types / track are set only on the workflows named in ``WORKFLOW_TAGS`` and only when empty;
  * stage names are matched with and without the prefix; sheet rows that match no stage are listed.

Run inside the backend container::

    python -m app.services.stage_group_backfill /tmp/Springer_Workflow_stages.xlsx            # dry run
    python -m app.services.stage_group_backfill /tmp/Springer_Workflow_stages.xlsx --apply    # save
"""
from __future__ import annotations

import argparse
import io
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.domains.workflow.models import StageMaster, WorkflowMaster

# Springer workbook: sheet → workflow it describes. The first is the main sheet (Stage Master defaults).
SPRINGER_SHEETS: dict[str, str] = {
    "Springer-stage master": "SPC-Full-Book",
    "Springer-Design stage Master": "SPC-Design",
    "Springer-Art stage Master": "SPC-Art",
    "Springer-Sample Stage Master": "SPC-SAMPLE",
}

# Sheet name → live stage name (without prefix) where the sheet uses another name for the stage.
SPRINGER_ALIASES: dict[str, str] = {
    "Sample Pre-editing": "Pre-editing",
    "Sample Typesetting": "Sample chapters + FM",
}

# Workflow → (track, project types it is chosen for after MA). Agreed in the plan; editable in Workflow Builder.
WORKFLOW_TAGS: dict[str, tuple[str, list[str]]] = {
    "SPC-Full-Book": ("manuscript", ["FULL_SERVICE", "REPRINT", "RE_EDITION"]),
    "SPC-Art": ("art", ["FULL_SERVICE", "TYPESETTING", "REPRINT", "RE_EDITION", "ART_PROCESS"]),
    "SPC-Design": ("design", ["FULL_SERVICE", "TYPESETTING", "REPRINT", "RE_EDITION", "DESIGN_ONLY"]),
    "SPC-SAMPLE": ("sample", []),
    "WF-10 Paging Only XML": ("manuscript", ["TYPESETTING"]),
    "WF-04 Copyediting Only": ("manuscript", ["COPYEDITING"]),
}


def _clean(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def read_workbook(content: bytes, sheets: dict[str, str]) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """[(sheet title, workflow, [(group, stage)])] for the sheets named in ``sheets``, in ``sheets`` order.
    The group column is the one headed "...group..."; the stage column "Stage" / "Stages"."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    by_title = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    out = []
    for title, wf in sheets.items():
        ws = by_title.get(title.strip().lower())
        if ws is None:
            continue
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        g_col = s_col = None
        start = 0
        for h, cells in enumerate(rows[:20]):
            heads = [_clean(c).lower() for c in cells]
            g = next((i for i, t in enumerate(heads) if "group" in t), None)
            s = next((i for i, t in enumerate(heads) if re.fullmatch(r"stages?( name)?", t)), None)
            if g is not None and s is not None:
                g_col, s_col, start = g, s, h + 1
                break
        if g_col is None:
            continue
        pairs = []
        for r in rows[start:]:
            st = _clean(r[s_col] if s_col < len(r) else None)
            grp = _clean(r[g_col] if g_col < len(r) else None)[:100]
            if st and grp:
                pairs.append((grp, st))
        out.append((ws.title, wf, pairs))
    return out


def plan(db: Session, content: bytes, prefix: str = "SPC-", sheets: Optional[dict[str, str]] = None,
         tags: Optional[dict[str, tuple[str, list[str]]]] = None, aliases: Optional[dict[str, str]] = None) -> dict:
    """What a backfill would change. Nothing is written.

    Stages without the prefix (shared by every client, e.g. Manuscript Analysis) never get a Stage Master
    group from a client's workbook: their group is saved on that client's workflows only."""
    sheets = sheets or SPRINGER_SHEETS
    tags = WORKFLOW_TAGS if tags is None else tags
    aliases = {k.lower(): v for k, v in (SPRINGER_ALIASES if aliases is None else aliases).items()}
    stages = {s.stage_name.lower(): s for s in db.query(StageMaster).all()}
    wf_rows = db.query(WorkflowMaster).filter(WorkflowMaster.project_code.is_(None)).all()
    by_wf: dict[str, list[WorkflowMaster]] = {}
    for r in wf_rows:
        by_wf.setdefault(r.workflow_name, []).append(r)

    def live(name: str, wf: str) -> Optional[str]:
        """Stage Master name, else the name of a stage on the sheet's workflow (rows may name a stage that
        is not in Stage Master)."""
        name = aliases.get(name.lower(), name)
        on_wf = {r.stage_name.lower(): r.stage_name for r in by_wf.get(wf, [])}
        for cand in (f"{prefix}{name}", name):
            if cand.lower() in stages:
                return stages[cand.lower()].stage_name
            if cand.lower() in on_wf:
                return on_wf[cand.lower()]
        return None

    book = read_workbook(content, sheets)
    main_wf = next(iter(sheets.values()), None)
    default: dict[str, str] = {}          # stage → group (Stage Master)
    per_wf: dict[str, dict[str, str]] = {}  # workflow → stage → group from its sheet
    unmatched: list[str] = []
    for title, wf, pairs in book:
        for grp, st in pairs:
            name = live(st, wf)
            if name is None:
                unmatched.append(f"{title}: {st}")
                continue
            own = name.lower() in stages and (not prefix or name.startswith(prefix))
            if wf == main_wf and own:
                default.setdefault(name, grp)
            per_wf.setdefault(wf, {}).setdefault(name, grp)
    # stages only in other sheets: their sheet's group becomes the default when all sheets agree
    for wf, m in per_wf.items():
        for st, grp in m.items():
            if st not in default and st.lower() in stages and (not prefix or st.startswith(prefix)) \
                    and all(mm.get(st, grp) == grp for mm in per_wf.values()):
                default[st] = grp

    stage_changes, stage_kept = [], []
    for st, grp in sorted(default.items()):
        cur = stages[st.lower()].stage_group
        if not cur:
            stage_changes.append({"stage": st, "group": grp})
        elif cur != grp:
            stage_kept.append({"stage": st, "current": cur, "sheet": grp})

    override_changes, override_kept, missing_wf = [], [], []
    for wf, m in per_wf.items():
        rows = {r.stage_name: r for r in by_wf.get(wf, [])}
        if not rows:
            missing_wf.append(wf)
            continue
        for st, grp in m.items():
            if default.get(st) == grp or st not in rows:
                continue
            cur = rows[st].stage_group
            if not cur:
                override_changes.append({"workflow": wf, "stage": st, "group": grp, "default": default.get(st)})
            elif cur != grp:
                override_kept.append({"workflow": wf, "stage": st, "current": cur, "sheet": grp})

    tag_changes = []
    for wf, (track, types) in tags.items():
        rows = by_wf.get(wf)
        if not rows:
            if wf not in missing_wf:
                missing_wf.append(wf)
            continue
        cur_track = rows[0].track
        cur_types = list(rows[0].project_types or [])
        new_track = track if not cur_track else None
        new_types = types if (types and not cur_types) else None
        if new_track or new_types:
            tag_changes.append({"workflow": wf, "track": new_track, "current_track": cur_track,
                                "project_types": new_types, "current_types": cur_types})

    return {"stage_groups": stage_changes, "stage_groups_kept": stage_kept,
            "workflow_overrides": override_changes, "workflow_overrides_kept": override_kept,
            "workflow_tags": tag_changes, "unmatched": unmatched, "missing_workflows": missing_wf}


def apply(db: Session, result: dict) -> dict:
    """Write a ``plan()`` result (empty values only, as planned)."""
    n_st = n_ov = n_tag = 0
    stages = {s.stage_name: s for s in db.query(StageMaster).all()}
    for c in result["stage_groups"]:
        st = stages.get(c["stage"])
        if st is not None and not st.stage_group:
            st.stage_group = c["group"]
            n_st += 1
    for c in result["workflow_overrides"]:
        rows = db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == c["workflow"],
                                               WorkflowMaster.stage_name == c["stage"],
                                               WorkflowMaster.project_code.is_(None)).all()
        for r in rows:
            if not r.stage_group:
                r.stage_group = c["group"]
                n_ov += 1
    for c in result["workflow_tags"]:
        rows = db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == c["workflow"],
                                               WorkflowMaster.project_code.is_(None)).all()
        for r in rows:
            if c["track"] and not r.track:
                r.track = c["track"]
            if c["project_types"] and not (r.project_types or []):
                r.project_types = list(c["project_types"])
        n_tag += 1
    db.commit()
    return {"stage_groups": n_st, "workflow_overrides": n_ov, "workflows_tagged": n_tag}


def _print(result: dict) -> None:
    print(f"Stage Master groups to fill: {len(result['stage_groups'])}")
    for c in result["stage_groups"]:
        print(f"  {c['stage']:<45} → {c['group']}")
    if result["stage_groups_kept"]:
        print(f"Stage Master groups already set (kept): {len(result['stage_groups_kept'])}")
        for c in result["stage_groups_kept"]:
            print(f"  {c['stage']:<45} keeps {c['current']} (sheet: {c['sheet']})")
    print(f"Workflow overrides to fill: {len(result['workflow_overrides'])}")
    for c in result["workflow_overrides"]:
        print(f"  {c['workflow']:<24} {c['stage']:<40} → {c['group']} (Stage Master: {c['default'] or '—'})")
    for c in result["workflow_overrides_kept"]:
        print(f"  kept: {c['workflow']} {c['stage']} = {c['current']} (sheet: {c['sheet']})")
    print(f"Workflow track / project types to fill: {len(result['workflow_tags'])}")
    for c in result["workflow_tags"]:
        print(f"  {c['workflow']:<24} track {c['track'] or '(kept ' + str(c['current_track']) + ')'} · "
              f"types {', '.join(c['project_types']) if c['project_types'] else '(kept ' + (', '.join(c['current_types']) or 'none') + ')'}")
    if result["unmatched"]:
        print(f"Sheet rows with no matching stage (skipped): {len(result['unmatched'])}")
        for u in result["unmatched"]:
            print(f"  {u}")
    if result["missing_workflows"]:
        print(f"Workflows not found (skipped): {', '.join(result['missing_workflows'])}")


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("xlsx")
    ap.add_argument("--prefix", default="SPC-")
    ap.add_argument("--apply", action="store_true", help="save (default: dry run)")
    args = ap.parse_args(argv)
    from app.database import SessionLocal
    import app.models  # noqa: F401  (register relationships)
    content = open(args.xlsx, "rb").read()
    db = SessionLocal()
    try:
        result = plan(db, content, prefix=args.prefix)
        _print(result)
        if args.apply:
            print("Saved:", apply(db, result))
        else:
            print("\nDry run: nothing was saved. Re-run with --apply to save.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

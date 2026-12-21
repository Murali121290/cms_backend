"""Service project types, the tracks each one plans after MA, and stage groups on the planning page.

A project's type (projects.project_type) picks its workflows automatically once MA is completed:
for each track the type needs, the client's workflow with that track tagged for the type
(workflow_master.project_types). The older content types (TX, FB, ANC, PPT, ART) pick nothing —
the PM chooses in Step A as before.
"""
from __future__ import annotations

from typing import Iterable, Optional

# code → label, in the order the dropdown shows them
SERVICE_TYPES: dict[str, str] = {
    "FULL_SERVICE": "Full service management",
    "TYPESETTING": "Only typesetting",
    "COPYEDITING": "Only copyediting",
    "ART_PROCESS": "Only art process",
    "REPRINT": "Reprint",
    "RE_EDITION": "Re-edition",
    "DESIGN_ONLY": "Design only",
}

# Track → "yes" (always) or "if_files" (only when MA found art / design files).
# Full service / Only typesetting / Reprint / Re-edition always plan all three tracks: Art (images to process) and
# Design are part of the service even when MA found no art or design files yet — applying the Art track creates
# "Ch NN - Art" from the manuscript chapters and the Design track creates the Design chapter.
_WITH_ART_DESIGN = {"manuscript": "yes", "art": "yes", "design": "yes"}
TRACK_RULES: dict[str, dict[str, str]] = {
    "FULL_SERVICE": _WITH_ART_DESIGN,
    "TYPESETTING": _WITH_ART_DESIGN,
    "REPRINT": _WITH_ART_DESIGN,
    "RE_EDITION": _WITH_ART_DESIGN,
    "COPYEDITING": {"manuscript": "yes"},
    "ART_PROCESS": {"art": "yes"},
    "DESIGN_ONLY": {"design": "yes"},
}

PLAN_TRACKS = ("manuscript", "art", "design")


def clean_project_types(values: Optional[Iterable[str]]) -> list[str]:
    """Known service-type codes only, in dropdown order, no duplicates."""
    want = {str(v).strip().upper() for v in (values or []) if str(v).strip()}
    unknown = want - SERVICE_TYPES.keys()
    if unknown:
        raise ValueError(f"Unknown project type(s): {', '.join(sorted(unknown))}.")
    return [k for k in SERVICE_TYPES if k in want]


def tracks_for(project_type: Optional[str], *, has_art: bool, has_design: bool) -> list[str]:
    """Tracks to plan for this project type; [] for an older or missing type (manual Step A)."""
    rule = TRACK_RULES.get((project_type or "").strip().upper())
    if not rule:
        return []
    found = {"manuscript": True, "art": has_art, "design": has_design}
    return [t for t in PLAN_TRACKS if rule.get(t) == "yes" or (rule.get(t) == "if_files" and found[t])]


def pick_workflows(project_type: Optional[str], client_code: Optional[str], workflows: Iterable,
                   *, has_art: bool, has_design: bool) -> dict[str, dict]:
    """{track: {"workflow": name | None, "options": [names], "reason": str}} for each track the type plans.

    `workflows` are WorkflowMaster rows (any order, several rows per workflow). Only active, non-project-copy
    workflows of the client count (a workflow with no clients set is open to all, used when the client has none). None = no tagged workflow: the PM picks one in Step A.
    """
    code = (project_type or "").strip().upper()
    client = (client_code or "").strip().lower()
    per: dict[str, dict] = {}
    for w in workflows:
        if getattr(w, "project_code", None) or not getattr(w, "active_status", True):
            continue
        name = w.workflow_name
        if name in per:
            continue
        divs = [str(d).strip().lower() for d in (w.division_codes or []) if str(d).strip()]
        if client and divs and client not in divs:
            continue
        per[name] = {"track": (w.track or "").lower(), "types": [str(t).upper() for t in (w.project_types or [])],
                     "own": bool(divs)}
    out: dict[str, dict] = {}
    for track in tracks_for(code, has_art=has_art, has_design=has_design):
        tagged = [(n, m) for n, m in per.items() if m["track"] == track and code in m["types"]]
        # the client's own workflows first; a workflow open to every client only when the client has none
        options = sorted(n for n, m in tagged if m["own"]) or sorted(n for n, m in tagged)
        label = SERVICE_TYPES.get(code, code)
        out[track] = {
            "workflow": options[0] if options else None,
            "options": options,
            "reason": (f"Tagged for {label}" if len(options) == 1
                       else f"{len(options)} workflows tagged for {label}; the first is chosen" if options
                       else f"No workflow of this client is tagged for {label} — pick one"),
        }
    return out


def stage_group_of(stage_name: str, workflow_row=None, stage_master=None) -> Optional[str]:
    """The workflow's own group for the stage, else the Stage Master group, else None (no group)."""
    g = (getattr(workflow_row, "stage_group", None) or "").strip()
    if g:
        return g
    g = (getattr(stage_master, "stage_group", None) or "").strip()
    return g or None

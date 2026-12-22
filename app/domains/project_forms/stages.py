"""Form stages: the short stage list the Instruction Sheet and Query Form use, and how a real
Stage Management stage maps onto it.

A stage's form stage = stage_master.form_stage (Admin override) → "Index" when the name says index
→ its stage group (GROUP_TO_FORM) → its own name when that is a form stage name → None.
Same rule as frontend/src/utils/formStages.ts.
"""
from __future__ import annotations

import re
from typing import Optional

ALL = "All stages"
PM = "PM"
ANY = "*"   # the Query form's "Stages" column: any other stage
FORM_STAGES = ["Manuscript Analysis", "Art", "Design", "Preediting", "Language editing", "First Proof",
               "Revise1", "Revise2", "Index", "Digital", PM]

# Order of work per track (queries go to a later stage or the PM).
CHAINS = {
    "manuscript": FORM_STAGES,
    "art": ["Art", "Preediting", "Language editing", "First Proof", "Revise1", "Revise2", "Index", "Digital", PM],
    "design": ["Design", "Preediting", "Language editing", "First Proof", "Revise1", "Revise2", "Index", "Digital", PM],
}

GROUP_TO_FORM = {
    "input": PM, "art": "Art", "design": "Design", "cover": "Design", "final": "Design",
    "preediting": "Preediting", "pre-editing": "Preediting",
    "language editing": "Language editing", "copyediting": "Language editing",
    "firstproof": "First Proof", "first proof": "First Proof", "typesetting": "First Proof",
    "revise 1": "Revise1", "revise1": "Revise1", "revise 2": "Revise2", "revise2": "Revise2",
    "index": "Index", "alttext": "Digital", "alt text": "Digital", "digital delivery": "Digital", "digital": "Digital",
    "printer": PM, "pm": PM, "pm stages": PM,
    "manuscript analysis": "Manuscript Analysis", "ma": "Manuscript Analysis",
}
_NAME_TO_FORM = {s.casefold(): s for s in FORM_STAGES}
_NAME_TO_FORM.update({"pre-editing": "Preediting", "copyediting": "Language editing", "ma": "Manuscript Analysis"})


def _key(v: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (v or "").strip()).casefold()


def form_stage_of(stage) -> Optional[str]:
    """`stage` is a StageMaster row (or anything with stage_name / stage_group / form_stage)."""
    if stage is None:
        return None
    override = (getattr(stage, "form_stage", None) or "").strip()
    if override in FORM_STAGES:
        return override
    name = getattr(stage, "stage_name", None) or ""
    if re.search(r"\bindex", name, re.I):
        return "Index"
    g = _key(getattr(stage, "stage_group", None))
    if g and g in GROUP_TO_FORM:
        return GROUP_TO_FORM[g]
    return _NAME_TO_FORM.get(_key(name))


def form_stage_for_name(db, stage_name: Optional[str]) -> Optional[str]:
    """Form stage of a Stage Management stage by name; a form stage name passes through."""
    if not stage_name:
        return None
    if stage_name in FORM_STAGES:
        return stage_name
    from app.domains.workflow.models import StageMaster
    sm = db.query(StageMaster).filter(StageMaster.stage_name == stage_name).first()
    if sm is not None:
        return form_stage_of(sm)
    return _NAME_TO_FORM.get(_key(stage_name))


def chapter_track(chapter: str) -> str:
    c = (chapter or "").strip()
    if re.search(r"-\s*art$", c, re.I):
        return "art"
    if c.casefold() == "design":
        return "design"
    return "manuscript"


def chapter_label(project_code: str, chapter: str) -> str:
    """PRJ123 - CH 01 / PRJ123 - CH 01 - Art / PRJ123 - Design."""
    c = (chapter or "").strip()
    m = re.match(r"^ch\s*(\d+)\s*-\s*art$", c, re.I)
    if m:
        return f"{project_code} - CH {m.group(1).zfill(2)} - Art"
    if c.isdigit():
        return f"{project_code} - CH {c.zfill(2)}"
    return f"{project_code} - {c}"


def default_route(from_stage: str, to_stage: str) -> bool:
    """Default matrix: any later stage + the PM; the "Stages" (any) column off."""
    if to_stage == ANY or from_stage == to_stage or from_stage == PM:
        return False
    if to_stage == PM:
        return True
    return FORM_STAGES.index(to_stage) > FORM_STAGES.index(from_stage)

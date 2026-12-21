"""Stage rounds: the same stage more than once in one workflow, e.g. Design correction three times.

Stage order (WorkflowMaster previous/next), stage rows (StageDetail) and every report work by stage *name*,
so a repeated stage gets its own stage_master row: "Design correction · Round 2", "· Round 3", … with
round_of = "Design correction". A round is created automatically (Workflow Management save, Edit stages ›
Repeat) as a copy of the original: same owner, TAT, group, clients, roles, checklist. Changing those on the
original changes them on every round too.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.workflow.models import StageMaster

SEP = " · Round "
_RE = re.compile(r"^(?P<base>.+?) · Round (?P<n>\d+)$")

# copied from the original to each round, and kept in step when the original changes
FOLLOW_FIELDS = (
    "description", "owner_designation", "group_email", "owner_username", "client_owners",
    "sla_level1", "sla_level2", "sla_level3", "sla_level4", "sla_level5",
    "pages_level1", "pages_level2", "pages_level3", "pages_level4", "pages_level5",
    "tat_rule", "client_tat", "roles", "processing_actions", "handback_checklist", "direct_move",
    "stage_group", "clients",
)


def round_name(base: str, n: int) -> str:
    return base if n <= 1 else f"{base}{SEP}{n}"


def parse(name: Optional[str]) -> Optional[tuple[str, int]]:
    """("Design correction", 2) for "Design correction · Round 2"; None for an ordinary name."""
    m = _RE.match((name or "").strip())
    return (m.group("base"), int(m.group("n"))) if m else None


def base_of(name: str) -> str:
    p = parse(name)
    return p[0] if p else name


def round_no(name: str) -> int:
    p = parse(name)
    return p[1] if p else 1


def next_round(stage: str, names: Iterable[str]) -> str:
    """The next round of `stage` (or of the stage it is a round of) after the rounds in `names`."""
    base = base_of(stage)
    top = max((round_no(n) for n in names if base_of(n) == base), default=0)
    return round_name(base, max(top, 1) + 1)


def _stage(db: Session, name: str) -> Optional[StageMaster]:
    return db.execute(select(StageMaster).where(StageMaster.stage_name == name)).scalars().first()


def is_new_round(db: Session, name: str) -> bool:
    """A round name whose original exists but which has no stage_master row yet."""
    p = parse(name)
    return bool(p) and _stage(db, name) is None and _stage(db, p[0]) is not None


def ensure(db: Session, name: str) -> Optional[StageMaster]:
    """The stage_master row for a round name, created from its original when missing (flush, no commit).
    Returns None for a name that is not a round of an existing stage."""
    p = parse(name)
    if not p:
        return None
    sm = _stage(db, name)
    if sm is not None:
        return sm
    base = _stage(db, p[0])
    if base is None:
        return None
    if len(name) > 100:
        raise HTTPException(status_code=422, detail=f"Stage name too long for a round: {name!r}.")
    sm = StageMaster(stage_name=name, round_of=base.stage_name, round_no=p[1],
                     active_status=bool(base.active_status))
    for f in FOLLOW_FIELDS:
        v = getattr(base, f, None)
        setattr(sm, f, list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
    db.add(sm)
    db.flush()
    return sm


def name_rounds(db: Session, names: list[str]) -> list[str]:
    """A workflow's stage list with repeats named as rounds: the 2nd "Design correction" becomes
    "Design correction · Round 2". Creates the missing round stages."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for n in names:
        base = base_of(n)
        nxt = seen.get(base, 0) + 1
        want = max(round_no(n), nxt)
        name = round_name(base, want)
        while name in out:                     # never two rows with one name
            want += 1
            name = round_name(base, want)
        seen[base] = want
        out.append(name)
    for n in out:
        if parse(n):
            ensure(db, n)
    return out


def follow_original(db: Session, original: StageMaster, fields: Iterable[str]) -> int:
    """Copy the changed fields of an original stage to its rounds. Returns how many rounds changed."""
    fields = [f for f in fields if f in FOLLOW_FIELDS]
    if not fields or original.round_of:
        return 0
    rows = db.execute(select(StageMaster).where(StageMaster.round_of == original.stage_name)).scalars().all()
    for r in rows:
        for f in fields:
            v = getattr(original, f, None)
            setattr(r, f, list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
    return len(rows)

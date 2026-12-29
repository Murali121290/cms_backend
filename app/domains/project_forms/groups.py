"""The project's own stage groups for the Instruction Sheet and Query Form.

A project works in the stage groups of its client workflows (Manuscript / Art / Design, see the Stage group
planner). Each stage of those workflows lands in one form row ("key"):

  1. the Admin override stage_master.form_stage when it names PM, Index or one of the project's groups
  2. PM   when the stage's owner is the project's PM (owner_username __project_pm__ or a PM role)
  3. Index when the stage name says index (Index stays its own row)
  4. its group: workflow_master.stage_group, else stage_master.stage_group
  5. else the stage's own name

The row is labelled "Track › Group" (Manuscript › Language Editing, Art › Art, Design › Cover); PM is "PM".
A group whose stages are all PM-owned disappears (e.g. Design › Final).

A project with no workflow stages yet (no workflow chosen, older projects) keeps the old fixed list
(stages.FORM_STAGES): `ProjectGroups.legacy` is True and everything behaves as before.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.domains.project_forms import stages as fs

TRACKS = ("manuscript", "art", "design")
TRACK_LABEL = {"manuscript": "Manuscript", "art": "Art", "design": "Design", "pm": "PM"}
INDEX = "Index"


def _norm(v: Optional[str]) -> str:
    return re.sub(r"[\s_\-]+", "", (v or "").casefold())


def _track_of_workflow(row, name: str) -> str:
    t = (getattr(row, "track", None) or "").strip().casefold()
    if t in TRACKS:
        return t
    n = (name or "").casefold()
    if re.search(r"\bart\b", n):
        return "art"
    if "design" in n or "cover" in n:
        return "design"
    return "manuscript"


@dataclass
class Group:
    key: str
    track: str
    stages: list[str] = field(default_factory=list)
    workflows: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        if self.key == fs.PM:
            return fs.PM
        return f"{TRACK_LABEL.get(self.track, self.track.title())} › {self.key}"

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "track": "pm" if self.key == fs.PM else self.track,
                "stages": list(self.stages), "workflows": list(self.workflows)}


@dataclass
class ProjectGroups:
    groups: list[Group]                       # ordered; PM last
    legacy: bool = False
    stage_key: dict[tuple[str, str], str] = field(default_factory=dict)   # (workflow, stage) → key
    by_stage: dict[str, str] = field(default_factory=dict)                # stage → key (first workflow wins)

    @property
    def keys(self) -> list[str]:
        return [g.key for g in self.groups]

    def get(self, key: Optional[str]) -> Optional[Group]:
        return next((g for g in self.groups if g.key == key), None)

    def label(self, key: Optional[str]) -> Optional[str]:
        if not key:
            return key
        if key == fs.ALL:
            return fs.ALL
        g = self.get(key)
        return g.label if g else key

    def track(self, key: Optional[str]) -> Optional[str]:
        g = self.get(key)
        return g.track if g else None

    def order(self, key: Optional[str]) -> int:
        if key == fs.ALL:
            return -1
        return self.keys.index(key) if key in self.keys else 999

    def as_list(self) -> list[dict]:
        return [g.as_dict() for g in self.groups]


# ── building ────────────────────────────────────────────────────────────────────────────────────

def _legacy() -> ProjectGroups:
    track = {"Art": "art", "Design": "design"}
    return ProjectGroups(groups=[Group(key=s, track=track.get(s, "pm" if s == fs.PM else "manuscript"))
                                 for s in fs.FORM_STAGES], legacy=True)


def _stage_key(row, sm, valid_override: Optional[set] = None) -> str:
    from app.domains.workflow import access
    from app.domains.workflow.project_types import stage_group_of
    name = row.stage_name
    override = (getattr(sm, "form_stage", None) or "").strip() if sm is not None else ""
    if override == fs.PM:
        return fs.PM
    if override == INDEX:
        return INDEX
    if override and valid_override and override in valid_override:
        return override
    if sm is not None and access.owner_per_project(sm):
        return fs.PM
    if re.search(r"\bindex", name or "", re.I):
        return INDEX
    return stage_group_of(name, row, sm) or name


def project_workflows(db: Session, code: str) -> list[str]:
    """Project.workflow_name + its chapters' workflows; a project-private copy replaces its base workflow."""
    from app.domains.projects.models import Project
    from app.domains.workflow.models import ChapterInfo
    names: list[str] = []
    p = db.query(Project).filter(Project.project_code == code).first()
    if p is not None and (p.workflow_name or "").strip():
        names.append(p.workflow_name.strip())
    fd = p.file_details if p is not None and isinstance(p.file_details, dict) else {}
    tw = fd.get("track_workflows") if isinstance(fd.get("track_workflows"), dict) else {}
    for t in TRACKS:                       # the workflow chosen per track at planning
        w = (tw.get(t) or "").strip() if isinstance(tw.get(t), str) else ""
        if w and w not in names:
            names.append(w)
    for (w,) in db.query(ChapterInfo.workflow).filter(ChapterInfo.project == code).distinct().all():
        w = (w or "").strip()
        if w and w not in names:
            names.append(w)
    # a project copy ("BEP-Full Service · CODE · v1") is on its chapters' ChapterInfo.workflow already; chapters
    # left on the base keep it, so both stay (their groups merge by name)
    return names


def build(db: Session, workflows: Iterable[str]) -> ProjectGroups:
    """Groups of these workflows (in their order; Manuscript, then Art, then Design), PM last."""
    from app.domains.workflow.models import StageMaster
    from app.domains.workflow.stage_edits import ordered_rows
    per: list[tuple[str, str, list]] = []
    for w in workflows:
        rows = ordered_rows(db, w)
        if rows:
            per.append((w, _track_of_workflow(rows[0], w), rows))
    if not per:
        return _legacy()
    per.sort(key=lambda t: TRACKS.index(t[1]))
    names = {r.stage_name for _, _, rows in per for r in rows}
    sms = {s.stage_name: s for s in db.query(StageMaster).filter(StageMaster.stage_name.in_(names)).all()}
    # group names in play, so an Admin override naming one of them is honoured
    from app.domains.workflow.project_types import stage_group_of
    group_names = {stage_group_of(r.stage_name, r, sms.get(r.stage_name)) for _, _, rows in per for r in rows} - {None}
    out = ProjectGroups(groups=[])
    by_key: dict[str, Group] = {}
    pm = Group(key=fs.PM, track="pm")
    for w, track, rows in per:
        for r in rows:
            key = _stage_key(r, sms.get(r.stage_name), group_names)
            out.stage_key[(w, r.stage_name)] = key
            out.by_stage.setdefault(r.stage_name, key)
            g = pm if key == fs.PM else by_key.get(key)
            if g is None:
                g = by_key[key] = Group(key=key, track=track)
                out.groups.append(g)
            if r.stage_name not in g.stages:
                g.stages.append(r.stage_name)
            if w not in g.workflows:
                g.workflows.append(w)
    out.groups.append(pm)
    return out


def project_groups(db: Session, code: Optional[str]) -> ProjectGroups:
    if not code:
        return _legacy()
    return build(db, project_workflows(db, code))


def workflow_groups(db: Session, workflow: Optional[str]) -> ProjectGroups:
    return build(db, [workflow] if workflow else [])


def group_of_stage(db: Session, pg: ProjectGroups, stage_name: Optional[str],
                   workflow: Optional[str] = None) -> Optional[str]:
    """The form row of a chapter's current stage (a form row / group key passes through)."""
    if not stage_name:
        return None
    if pg.legacy:
        return fs.form_stage_for_name(db, stage_name)
    if stage_name in pg.keys:
        return stage_name
    if workflow and (workflow, stage_name) in pg.stage_key:
        return pg.stage_key[(workflow, stage_name)]
    if stage_name in pg.by_stage:
        return pg.by_stage[stage_name]
    # a stage outside the project's workflows: same rule on its Stage Master row
    from types import SimpleNamespace
    from app.domains.workflow.models import StageMaster
    sm = db.query(StageMaster).filter(StageMaster.stage_name == stage_name).first()
    if sm is None:
        return None
    key = _stage_key(SimpleNamespace(stage_name=stage_name, stage_group=None), sm, set(pg.keys))
    return key if key in pg.keys else None


# ── old fixed names → groups ────────────────────────────────────────────────────────────────────

_NAMES = {
    "Language editing": ("languageediting", "copyediting", "copyedit", "ce", "editing"),
    "Preediting": ("preediting", "preedit"),
    "First Proof": ("firstproof", "firstproofs", "typesetting", "1stproof", "fp", "proof"),
    "Revise1": ("revise1", "revises1", "secondproof", "2p", "2ndproof"),
    "Revise2": ("revise2", "revises2", "thirdproof", "3p", "3rdproof"),
    "Digital": ("alttext", "digitaldelivery", "digital", "epub", "ebook", "accessibility"),
    "Manuscript Analysis": ("manuscriptanalysis", "ma"),
}


def translate_legacy(old: Optional[str], pg: ProjectGroups) -> tuple[list[str], bool]:
    """Old fixed form stage → the project's group key(s); (keys, flagged). No match → ([All stages], True)."""
    old = (old or "").strip()
    if pg.legacy or old in (fs.ALL, fs.PM) or old in pg.keys:
        return [old], False
    work = [g for g in pg.groups if g.key != fs.PM]
    if old == INDEX:
        return ([INDEX], False) if INDEX in pg.keys else ([fs.ALL], True)

    def named(*cands: str) -> list[str]:
        return [g.key for g in work if _norm(g.key) in cands]

    def holding(pattern: str) -> list[str]:
        rx = re.compile(pattern, re.I)
        return [g.key for g in work if any(rx.search(s) for s in g.stages)]

    hits: list[str] = []
    if old == "Art":
        hits = [g.key for g in work if g.track == "art"] or named("art")
    elif old == "Design":
        hits = [g.key for g in work if g.track == "design"] or named("design", "cover")
    elif old == "Manuscript Analysis":
        hits = holding(r"manuscript\s*analysis|\bMA\b") or named(*_NAMES[old], "input")
    elif old == "Preediting":
        hits = named(*_NAMES[old]) or holding(r"pre-?\s*edit|ce\s*assessment") \
            or named(*_NAMES["Language editing"])
    elif old in _NAMES:
        hits = named(*_NAMES[old])
        if not hits and old == "Language editing":
            hits = holding(r"copy\s*edit|\bCE\b|language\s*edit")
    hits = [h for h in dict.fromkeys(hits) if h in pg.keys and pg.track(h) != "pm"]
    return (hits, False) if hits else ([fs.ALL], True)


def resolve_key(value: Optional[str], pg: ProjectGroups, allow_all: bool = True) -> Optional[str]:
    """A form row the API accepts: a group key, All stages, or an old fixed name translated (first match)."""
    v = (value or "").strip()
    if v == fs.ALL:
        return v if allow_all else None
    if v in pg.keys:
        return v
    if pg.legacy:
        return None
    keys, flagged = translate_legacy(v, pg)
    if flagged or not keys:
        return None
    return keys[0]


def matches(stored: Optional[str], key: Optional[str], pg: ProjectGroups) -> bool:
    """Does a stored form stage (a group key, or an old fixed name not yet converted) mean this row?"""
    if stored == key:
        return True
    if pg.legacy or not stored or not key or stored in pg.keys or stored == fs.ALL:
        return False
    keys, flagged = translate_legacy(stored, pg)
    return not flagged and key in keys


# ── query routes ────────────────────────────────────────────────────────────────────────────────

def default_route(pg: ProjectGroups, frm: str, to: str) -> bool:
    """Any later group of the same workflow track, Art/Design groups from Manuscript groups, manuscript groups
    from Art/Design, and the PM. The "Stages (any)" column is off."""
    if pg.legacy:
        return fs.default_route(frm, to)
    if to == fs.ANY or frm == to or frm == fs.PM:
        return False
    if to == fs.PM:
        return True
    tf, tt = pg.track(frm), pg.track(to)
    if tf is None or tt is None:
        return False
    if tf == tt:
        return pg.order(to) > pg.order(frm)
    return tf == "manuscript" or tt == "manuscript"


# ── converting stored rows ──────────────────────────────────────────────────────────────────────

CHECK_FLAG = "CHECK"     # an old row that matched none of the project's groups (moved to All stages)


def convert_project(db: Session, code: str, pg: Optional[ProjectGroups] = None) -> dict:
    """Rewrite the project's instructions / queries / acks from the old fixed names to its groups. Idempotent:
    values that already are group keys are left alone. An instruction for an old stage that maps to two groups
    (Digital → AltText + Digital Delivery) is copied to the second group."""
    from app.domains.project_forms.models import InstructionAck, ProjectInstruction, ProjectQuery
    pg = pg or project_groups(db, code)
    done = {"instructions": 0, "copied": 0, "flagged": 0, "queries": 0, "acks": 0}
    if pg.legacy:
        return done
    for i in db.query(ProjectInstruction).filter(ProjectInstruction.project_code == code).all():
        if i.form_stage in pg.keys or i.form_stage == fs.ALL:
            continue
        keys, flagged = translate_legacy(i.form_stage, pg)
        i.form_stage = keys[0]
        if flagged:
            i.flag = CHECK_FLAG
            done["flagged"] += 1
        done["instructions"] += 1
        for k in keys[1:]:
            db.add(ProjectInstruction(
                project_code=code, form_stage=k, text=i.text, source=i.source, reference=i.reference,
                po_field=i.po_field, chapters=i.chapters, priority=i.priority, version=i.version, status=i.status,
                flag=i.flag, deleted=i.deleted, created_by=i.created_by, updated_by=i.updated_by))
            done["copied"] += 1
    for q in db.query(ProjectQuery).filter(ProjectQuery.project_code == code).all():
        changed = False
        for col in ("from_stage", "to_stage", "escalated_from"):
            v = getattr(q, col)
            if not v or v in pg.keys:
                continue
            keys, flagged = translate_legacy(v, pg)
            if not flagged:
                setattr(q, col, keys[0])
                changed = True
        done["queries"] += int(changed)
    for a in db.query(InstructionAck).filter(InstructionAck.project_code == code).all():
        if a.form_stage and a.form_stage not in pg.keys:
            keys, flagged = translate_legacy(a.form_stage, pg)
            if not flagged:
                a.form_stage = keys[0]
                done["acks"] += 1
    db.flush()
    return done

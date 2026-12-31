"""Add or remove a stage after the plan is approved (some stages already done).

The stage order of a chapter is the WorkflowMaster previous/next chain of its workflow, read in ~35 places
(stage moves read the workflow on the chapter's StageDetail rows). So an edit never changes a shared workflow:
the project gets its own copy ("SPC-Full-Book · Blakey_190874 · v1", workflow_master.project_code set) with the
stage added or removed, and only the chapters the change applies to move to it (ChapterInfo.workflow and their
StageDetail rows). Chapters left out keep their workflow, so their history and order stay right.

  add X after A    : chapters whose current stage is A or earlier (A not finished). Already past A: not affected.
  remove X         : chapters that haven't started X (not current, no actual start, not completed).
  Completed / in-progress stages are never removed or reordered.
  reopen_completed (add only): a completed chapter whose last stage is A is reopened at X — its history stays,
  X starts today and waits for X's owner.

Dates: later not-started stages are re-chained in working days from the previous stage's due (each keeps its
length; a new stage gets its TAT from StageMaster), unless keep_dates. Every edit is written to
project.file_details["stage_edits_history"].
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.workflow import custody, rounds, stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster
from app.services import tat, tat_replan

EDIT_TRACKS = ("manuscript", "art", "design", "cover", "sample")


def _bad(msg: str, code: int = 422):  # 422 Unprocessable (name differs across Starlette versions)
    raise HTTPException(status_code=code, detail=msg)


# ── workflow chain ────────────────────────────────────────────────────────────

def ordered_rows(db: Session, workflow: Optional[str]) -> list[WorkflowMaster]:
    """Stage rows of a workflow in previous/next order (rows off the chain at the end, by id)."""
    if not workflow:
        return []
    rows = list(db.execute(select(WorkflowMaster).where(WorkflowMaster.workflow_name == workflow)
                           .order_by(WorkflowMaster.id.asc())).scalars().all())
    if not rows:
        return []
    by_name = {r.stage_name: r for r in rows}
    cur = next((r for r in rows if not (r.previous_stage or "").strip()), rows[0])
    out, seen = [], set()
    while cur is not None and cur.stage_name not in seen:
        out.append(cur)
        seen.add(cur.stage_name)
        cur = by_name.get(cur.next_stage) if cur.next_stage else None
    out += [r for r in rows if r.stage_name not in seen]
    return out


def chain(db: Session, workflow: Optional[str]) -> list[str]:
    return [r.stage_name for r in ordered_rows(db, workflow)]


def base_of(db: Session, workflow: str) -> str:
    row = db.execute(select(WorkflowMaster).where(WorkflowMaster.workflow_name == workflow)).scalars().first()
    return (getattr(row, "base_workflow", None) or workflow) if row else workflow


def display_name(db: Session, workflow: Optional[str]) -> Optional[str]:
    """"SPC-Full-Book (edited)" for a project copy, else the name."""
    if not workflow:
        return workflow
    row = db.execute(select(WorkflowMaster).where(WorkflowMaster.workflow_name == workflow)).scalars().first()
    if row is not None and getattr(row, "project_code", None):
        return f"{row.base_workflow or workflow} (edited)"
    return workflow


def _copy_name(db: Session, base: str, project_code: str, taken: set[str]) -> str:
    n = 1
    while True:
        name = f"{base} · {project_code} · v{n}"
        exists = db.execute(select(WorkflowMaster.id).where(WorkflowMaster.workflow_name == name)).first()
        if not exists and name not in taken:
            return name
        n += 1


def _write_copy(db: Session, *, source: str, name: str, names: list[str], project_code: str) -> None:
    src = ordered_rows(db, source)
    proto = src[0] if src else None
    base = (getattr(proto, "base_workflow", None) or source) if proto else source
    groups = {r.stage_name: getattr(r, "stage_group", None) for r in src}
    project_types = list(getattr(proto, "project_types", None) or [])
    for i, st in enumerate(names):
        db.add(WorkflowMaster(
            workflow_name=name,
            stage_name=st,
            previous_stage=names[i - 1] if i > 0 else None,
            next_stage=names[i + 1] if i < len(names) - 1 else None,
            description=f"{base} edited for {project_code}",
            division_codes=list(getattr(proto, "division_codes", None) or []),
            active_status=True,
            track=getattr(proto, "track", None),
            project_code=project_code,
            base_workflow=base,
            stage_group=groups.get(st),
            project_types=project_types,
        ))


# ── chapter state ─────────────────────────────────────────────────────────────

def _rows(db: Session, project_code: str, chapter: str) -> dict[str, StageDetail]:
    return {r.stage_name: r for r in db.execute(select(StageDetail).where(
        StageDetail.project == project_code, StageDetail.chapters == chapter)).scalars().all()}


def _started(sd: Optional[StageDetail]) -> bool:
    return bool(sd and (sd.actual_start_date or (sd.stage_status or "").lower() == "completed"
                        or sd.actual_end_date))


def _done(sd: Optional[StageDetail]) -> bool:
    return bool(sd and ((sd.stage_status or "").lower() == "completed" or sd.actual_end_date))


def chapter_finished(ci: ChapterInfo, names: list[str], rows: dict[str, StageDetail]) -> bool:
    if (ci.status or "").strip().lower() in ("complete", "completed"):
        return True
    live = [n for n in names if n in rows]
    return bool(live) and all(_done(rows[n]) for n in live)


def _track_chapters(db: Session, project_code: str, track: str) -> list[ChapterInfo]:
    cis = db.execute(select(ChapterInfo).where(ChapterInfo.project == project_code)).scalars().all()
    return sorted([c for c in cis if stage_service.chapter_track(c.chapters) == track],
                  key=lambda c: stage_service.chapter_sort_key(c.chapters))


# ── dates ─────────────────────────────────────────────────────────────────────

def _length(sd: StageDetail, cal: dict) -> int:
    ps, pe = stage_service.local_date(sd.planned_start_date), stage_service.local_date(sd.planned_end_date)
    if not ps or not pe or pe < ps:
        return 1
    return max(1, tat_replan.working_days_between(ps, pe + timedelta(days=1), cal))


def _tat_days(db: Session, project, ci: ChapterInfo, stage_name: str) -> int:
    sm = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first() or \
        db.execute(select(StageMaster).where(StageMaster.stage_name == rounds.base_of(stage_name))).scalars().first()
    try:
        days, _how, _est = tat.stage_days(tat.effective_rule(sm, project.division_code),
                                          tat.level_index(getattr(project, "composition", None)),
                                          tat_replan._chapter_input(ci, stage_name))
    except Exception:
        days = None
    return max(1, int(math.ceil(days))) if days else 1


def _rechain(names: list[str], rows: dict[str, StageDetail], start_after: Optional[date], new_stage: Optional[str],
             new_days: int, cal: dict) -> tuple[dict[str, tuple[date, date]], Optional[date], Optional[date]]:
    """Planned (start, due) for every not-started stage after `start_after`, in order. Returns (plan, old finish,
    new finish)."""
    plan: dict[str, tuple[date, date]] = {}
    cursor = tat_replan.next_working_day(start_after, cal) if start_after else \
        tat_replan.ensure_working_day(stage_service.today_local(), cal)
    old_finish = max((stage_service.local_date(r.planned_end_date) for r in rows.values() if r.planned_end_date),
                     default=None)
    for n in names:
        sd = rows.get(n)
        if n == new_stage:
            days = new_days
        elif sd is None or _started(sd):
            continue
        else:
            days = _length(sd, cal)
        due = tat_replan.due_after(cursor, days, cal)
        plan[n] = (cursor, due)
        cursor = tat_replan.next_working_day(due, cal)
    new_finish = max([d for (_s, d) in plan.values()] + [stage_service.local_date(r.planned_end_date)
                     for n, r in rows.items() if n not in plan and n in names and r.planned_end_date], default=None)
    return plan, old_finish, new_finish


def start_stage(db: Session, code: str, ci: ChapterInfo, sd: StageDetail, *, from_stage: Optional[str],
                actor: Optional[str], at, extra: Optional[dict] = None) -> None:
    """Move the chapter into `sd`'s stage now: started, the Stage Management owner, an "arrived" event."""
    sd.actual_start_date = at
    sd.stage_status = "In-progress"
    sd.custody_status = custody.UNASSIGNED
    owner = stage_service.resolve_stage_owner_by_designation(db, sd.stage_name, project_code=code,
                                                             client_identifier=sd.client)
    if owner:
        sd.assignee_name = owner.username
        ci.current_assignee_name = owner.username
    custody.record_event(sd, "arrived", actor, to_status=custody.UNASSIGNED,
                         extra={"from_stage": from_stage, **(extra or {})}, at=at)
    ci.stage_name = sd.stage_name
    ci.status = "In-progress"


# ── plan ──────────────────────────────────────────────────────────────────────

@dataclass
class _Item:
    ci: ChapterInfo
    source: str
    names_after: list[str]
    plan: dict = field(default_factory=dict)
    old_finish: Optional[date] = None
    new_finish: Optional[date] = None
    reopen: bool = False


def plan_edit(db: Session, project, *, action: str, stage: str, after: Optional[str] = None,
              track: Optional[str] = None, chapters: Optional[list[str]] = None, keep_dates: bool = False,
              reopen_completed: bool = False):
    """(affected items, not-affected [{chapter, reason}]) — nothing is saved."""
    action = (action or "").strip().lower()
    stage = (stage or "").strip()
    after = (after or "").strip() or None
    if action not in ("add", "remove"):
        _bad("Action must be add or remove.")
    if not stage:
        _bad("Choose the stage.")
    if action == "add":
        if not after:
            _bad("Choose the stage the new stage comes after.")
        # a repeat ("Design correction · Round 2") is created from the original when it is saved
        if not db.execute(select(StageMaster.id).where(StageMaster.stage_name == stage)).first() \
                and not rounds.is_new_round(db, stage):
            _bad(f"Unknown stage {stage!r}.")
    code = project.project_code
    if chapters:
        wanted = {c.strip() for c in chapters if c and c.strip()}
        cis = [c for c in db.execute(select(ChapterInfo).where(ChapterInfo.project == code)).scalars().all()
               if c.chapters in wanted]
        missing = wanted - {c.chapters for c in cis}
        if missing:
            _bad(f"Not in this project: {', '.join(sorted(missing))}.")
    else:
        if (track or "") not in EDIT_TRACKS:
            _bad(f"Track must be one of {', '.join(EDIT_TRACKS)}.")
        cis = _track_chapters(db, code, track)
    if not cis:
        _bad("No chapters to change.")

    cal = tat_replan.load_calendar()
    items: list[_Item] = []
    skipped: list[dict] = []
    for ci in cis:
        wf = (ci.workflow or "").strip()
        names = chain(db, wf)
        rows = _rows(db, code, ci.chapters)
        label = ci.chapters
        if not names:
            skipped.append({"chapter": label, "reason": "no workflow yet"})
            continue
        if not rows:
            skipped.append({"chapter": label, "reason": "not planned yet — change it on the Planning page"})
            continue
        if chapter_finished(ci, names, rows):
            last = names[-1]
            if action == "add" and after == last and stage not in names:
                if not reopen_completed:
                    skipped.append({"chapter": label, "reason": "completed — tick \"Reopen completed chapters\""})
                    continue
                # Reopen: X after the last stage, starting today; the finished stages are not touched.
                s = tat_replan.ensure_working_day(stage_service.today_local(), cal)
                item = _Item(ci, wf, names + [stage], reopen=True)
                item.plan = {stage: (s, tat_replan.due_after(s, _tat_days(db, project, ci, stage), cal))}
                item.old_finish = max((stage_service.local_date(r.planned_end_date)
                                       for r in rows.values() if r.planned_end_date), default=None)
                item.new_finish = item.plan[stage][1]
                items.append(item)
                continue
            skipped.append({"chapter": label, "reason": "completed"})
            continue
        if action == "add":
            if stage in names:
                skipped.append({"chapter": label, "reason": f"already has {stage}"})
                continue
            if after not in names:
                skipped.append({"chapter": label, "reason": f"its workflow has no {after}"})
                continue
            i = names.index(after)
            # Finished `after` but still sitting on it (nothing later started): it moves into the new stage now.
            on_it = _done(rows.get(after)) and (ci.stage_name or "") == after and \
                not any(_started(rows.get(n)) for n in names[i + 1:])
            # moved on already with nowhere to go → starts the new stage now; in Ready to move → the PM's move
            waiting = on_it and (rows[after].custody_status or "") == custody.TRANSITIONED
            if _done(rows.get(after)) and not on_it:
                skipped.append({"chapter": label, "reason": f"already past {after}"})
                continue
            new_names = names[:i + 1] + [stage] + names[i + 1:]
            item = _Item(ci, wf, new_names, reopen=waiting)
            if waiting:
                tail = new_names[i + 1:]
                item.plan, item.old_finish, item.new_finish = _rechain(
                    tail, rows, None, stage, _tat_days(db, project, ci, stage), cal)
                items.append(item)
                continue
            if not keep_dates:
                prev = rows.get(after)
                start_after = stage_service.local_date(prev.planned_end_date) if prev else None
                tail = new_names[i + 1:]
                item.plan, item.old_finish, item.new_finish = _rechain(
                    tail, rows, start_after, stage, _tat_days(db, project, ci, stage), cal)
            else:
                prev = rows.get(after)
                s = tat_replan.next_working_day(stage_service.local_date(prev.planned_end_date), cal) \
                    if prev and prev.planned_end_date else tat_replan.ensure_working_day(stage_service.today_local(), cal)
                days = _tat_days(db, project, ci, stage)
                item.plan = {stage: (s, tat_replan.due_after(s, days, cal))}
                item.old_finish = item.new_finish = max(
                    (stage_service.local_date(r.planned_end_date) for r in rows.values() if r.planned_end_date), default=None)
            items.append(item)
        else:
            if stage not in names:
                skipped.append({"chapter": label, "reason": f"its workflow has no {stage}"})
                continue
            if stage == (ci.stage_name or "") or _started(rows.get(stage)):
                skipped.append({"chapter": label, "reason": f"already in or past {stage}"})
                continue
            new_names = [n for n in names if n != stage]
            if not new_names:
                skipped.append({"chapter": label, "reason": f"{stage} is its only stage"})
                continue
            item = _Item(ci, wf, new_names)
            if not keep_dates:
                i = names.index(stage)
                prev_name = next((n for n in reversed(names[:i]) if n in rows), None)
                prev = rows.get(prev_name) if prev_name else None
                start_after = stage_service.local_date(prev.planned_end_date) if prev and prev.planned_end_date else None
                tail = [n for n in names[i + 1:]]
                rows_wo = {k: v for k, v in rows.items() if k != stage}
                item.plan, _o, item.new_finish = _rechain(tail, rows_wo, start_after, None, 1, cal)
                item.old_finish = max((stage_service.local_date(r.planned_end_date)
                                       for r in rows.values() if r.planned_end_date), default=None)
            else:
                item.old_finish = max((stage_service.local_date(r.planned_end_date)
                                       for r in rows.values() if r.planned_end_date), default=None)
                item.new_finish = max((stage_service.local_date(r.planned_end_date)
                                       for k, r in rows.items() if k != stage and r.planned_end_date), default=None)
            items.append(item)
    return items, skipped


def _summary(db: Session, project, items: list[_Item], skipped: list[dict], names_for: dict[str, str]) -> dict:
    def iso(d):
        return d.isoformat() if d else None
    return {
        "affected": [{
            "chapter": it.ci.chapters,
            "current_stage": it.ci.stage_name,
            "from_workflow": it.source,
            "from_workflow_label": display_name(db, it.source),
            "to_workflow": names_for.get(it.source),
            "stages": it.names_after,
            "finish_old": iso(it.old_finish),
            "finish_new": iso(it.new_finish),
            "shift_days": (it.new_finish - it.old_finish).days if it.old_finish and it.new_finish else None,
            "reopened": it.reopen,
        } for it in items],
        "not_affected": skipped,
    }


def preview(db: Session, project, **kw) -> dict:
    items, skipped = plan_edit(db, project, **kw)
    taken: set[str] = set()
    names_for: dict[str, str] = {}
    for it in items:
        if it.source not in names_for:
            names_for[it.source] = _copy_name(db, base_of(db, it.source), project.project_code, taken)
            taken.add(names_for[it.source])
    return _summary(db, project, items, skipped, names_for)


def apply(db: Session, project, *, actor: str, reason: str, **kw) -> dict:
    """Make the project copies, move the affected chapters, add / delete the stage rows, re-date. Commits."""
    reason = (reason or "").strip()
    if not reason:
        _bad("Give a reason for the change.")
    items, skipped = plan_edit(db, project, **kw)
    if not items:
        _bad("No chapter can take this change: " + "; ".join(f"{s['chapter']} ({s['reason']})" for s in skipped)
             if skipped else "No chapter can take this change.", status.HTTP_409_CONFLICT)
    code = project.project_code
    action, stage, after = kw["action"].strip().lower(), kw["stage"].strip(), (kw.get("after") or "").strip() or None
    if action == "add":
        rounds.ensure(db, stage)    # a new round: same owner / TAT as the original

    # one copy per (source workflow, resulting chain)
    taken: set[str] = set()
    copies: dict[tuple[str, tuple[str, ...]], str] = {}
    for it in items:
        key = (it.source, tuple(it.names_after))
        if key not in copies:
            name = _copy_name(db, base_of(db, it.source), code, taken)
            taken.add(name)
            _write_copy(db, source=it.source, name=name, names=it.names_after, project_code=code)
            copies[key] = name
    db.flush()
    names_for = {it.source: copies[(it.source, tuple(it.names_after))] for it in items}

    now = stage_service.utc_now()
    for it in items:
        ci, new_wf = it.ci, copies[(it.source, tuple(it.names_after))]
        rows = _rows(db, code, ci.chapters)
        ci.workflow = new_wf
        for sd in rows.values():
            sd.workflow = new_wf
        if action == "add":
            sd = StageDetail(
                client=ci.client or project.division_code or "", project=code, chapters=ci.chapters,
                project_manager_name=project.project_manager, stage_name=stage, workflow=new_wf,
                complexity_level=getattr(project, "composition", None) or "Medium",
                stage_status="In-progress", custody_status=custody.UNASSIGNED,
                priority=getattr(project, "priority", None) or "Normal", history=[],
            )
            custody.record_event(sd, "stage_added", actor, to_status=custody.UNASSIGNED,
                                 extra={"after": after, "reason": reason, "message": f"{stage} added after {after}"},
                                 at=now)
            db.add(sd)
            rows[stage] = sd
            if it.reopen:
                # The completed chapter moves on to the new stage now: it waits in the owner's Inbound.
                start_stage(db, code, ci, sd, from_stage=after, actor=actor, at=now, extra={"reopened": True})
        else:
            sd = rows.pop(stage, None)
            if sd is not None:
                db.delete(sd)
        for n, (s, d) in it.plan.items():
            row = rows.get(n)
            if row is None:
                continue
            row.planned_start_date = tat_replan._at_local(s, row.planned_start_date) if row.planned_start_date \
                else tat_replan.at_local(s, 9)
            row.planned_end_date = tat_replan._at_local(d, row.planned_end_date)
        for idx, n in enumerate(it.names_after):
            if n in rows:
                rows[n].stage_level = idx + 1
        # A chapter that already finished its current stage with nowhere to go (it was the last stage then)
        # moves on now that a later stage exists.
        cur = ci.stage_name or ""
        # (Only when it was already moved on — "transitioned"; a stage waiting in Ready to move stays for the PM.)
        if not it.reopen and cur in it.names_after and _done(rows.get(cur)) \
                and (rows[cur].custody_status or "") == custody.TRANSITIONED:
            later = it.names_after[it.names_after.index(cur) + 1:]
            if not any(_started(rows.get(n)) for n in later):
                skip = stage_service.project_skipped_stages(db, code, ci.chapters)
                nxt = next((n for n in later if n in rows and (n not in skip or n == stage)), None)
                if nxt:
                    start_stage(db, code, ci, rows[nxt], from_stage=cur, actor=actor, at=now)
                    it.reopen = True

    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    tw = dict(fd.get("track_workflows") or {}) if isinstance(fd.get("track_workflows"), dict) else {}
    track = kw.get("track")
    if track and track != "sample":
        # chapters added to this track later get the edited chain too
        cur = (tw.get(track) or "").strip()
        moved = next((names_for[s] for s in names_for if s == cur), None) or \
            (next(iter(names_for.values())) if len(set(names_for.values())) == 1 else None)
        if moved:
            tw[track] = moved
            fd["track_workflows"] = tw
            if track == "manuscript":
                project.workflow_name = moved
    if action == "add":
        # A stage skipped in Step A and now added back must not stay skipped (the move would jump over it).
        sk = dict(fd.get("skipped_stages") or {}) if isinstance(fd.get("skipped_stages"), dict) else {}
        for trk in {stage_service.chapter_track(it.ci.chapters) for it in items}:
            if stage in (sk.get(trk) or []):
                sk[trk] = [x for x in sk[trk] if x != stage]
        if sk != (fd.get("skipped_stages") or {}):
            fd["skipped_stages"] = sk
    hist = list(fd.get("stage_edits_history") or [])
    hist.append({
        "action": action, "stage": stage, "after": after, "track": track,
        "chapters": [it.ci.chapters for it in items],
        "not_affected": skipped,
        "workflows": sorted(set(names_for.values())),
        "keep_dates": bool(kw.get("keep_dates")),
        "reopened": [it.ci.chapters for it in items if it.reopen],
        "changed_by": actor, "reason": reason, "timestamp": now.isoformat(),
    })
    fd["stage_edits_history"] = hist
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()
    out = _summary(db, project, items, skipped, names_for)
    out["message"] = (f"{stage} {'added after ' + after if action == 'add' else 'removed'} for "
                      f"{len(items)} chapter{'s' if len(items) != 1 else ''}")
    return out

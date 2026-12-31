"""Stages that run before the workflow, in parallel with Manuscript Analysis, on the same input files.

Set up in Stage Management: a stage with ``StageMaster.parallel_with_ma`` for the project's client
(``StageMaster.clients``; [] = every client). Today: **CE assessment** (the text files; owner e.g. Madhu) and
**Art Analysis** (the art files; owner e.g. Samson, graphics manager). The owner is the stage owner for the client.

When the Project launch inputs are sent to MA (not later batches), each such stage gets its own task on the batch's Inputs row ("Inputs" / "Inputs B2"),
due in 2 working days, and its owner is added to the "Manuscript Analysis Triggered" mail.

* MA and the parallel stages never wait for each other. The PM's "Ready for planning" comes when all are done:
  the MA completed mail lists each one's state; when the last parallel stage finishes after MA, it sends
  "Ready for planning".
* Approving new chapters waits for the open stage of their track (CE assessment → manuscript / sample chapters,
  Art Analysis → art chapters), unless the PM gives a reason (kept as ``override``; the task stays open).
* The workflow's own copy of that stage ("BEP-CE assessment", "BEP-Art Analysis") is skipped for its track,
  like Manuscript Analysis.
* Levels are information for the PM; they do not change TAT levels.

State: ``project.file_details["parallel_stages"][str(batch_no)][stage_name]``.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.projects.models import Project
from app.domains.workflow import custody, stage_service
from app.domains.workflow.models import StageDetail, StageMaster, WorkflowMaster

logger = logging.getLogger(__name__)

TEXT_EXT = {"doc", "docx", "rtf", "odt", "txt", "tex"}
ART_EXT = {"png", "jpg", "jpeg", "gif", "tif", "tiff", "svg", "eps", "ai", "psd", "pdf"}
FOLDER = "Assessments"

# kind → what the stage reads and what its form asks
KINDS: dict[str, dict[str, Any]] = {
    "ce": {
        "label": "CE assessment",
        "file_label": "Edit level",
        "file_levels": ["Light", "Medium", "Heavy"],
        "summary_levels": ["Light", "Medium", "Heavy"],
        "summary_fields": ["language", "pages_per_day", "style", "queries", "notes"],
        "tracks": ("manuscript", "sample"),
        "wf_re": re.compile(r"(^|[^a-z])ce[\s_\-]*assessment\b", re.I),
    },
    "art": {
        "label": "Art Analysis",
        "file_label": "Treatment",
        "file_levels": ["As is", "Relabel", "Redraw", "New"],
        "summary_levels": ["Simple", "Medium", "Complex"],
        "summary_fields": ["art_count", "queries", "notes"],
        "tracks": ("art",),
        "wf_re": re.compile(r"(^|[^a-z])art[\s_\-]*analysis\b", re.I),
    },
}


def kind_of(stage_name: str) -> str:
    return "art" if re.search(r"(^|[^a-z])art([^a-z]|$)", stage_name or "", re.I) else "ce"


# ── setup ──────────────────────────────────────────────────────────────────────────────────────────────────

def _client_code(db: Session, project: Project) -> str:
    from app.domains.workflow import access
    return access.project_client_code(db, project.project_code) or (project.division_code or "")


def stages_for(db: Session, project: Project) -> list[StageMaster]:
    """The parallel-with-MA stages for this project's client (none → MA only, as before)."""
    from app.domains.workflow.access import client_code_key
    key = client_code_key(_client_code(db, project))
    out = []
    for st in (db.query(StageMaster)
               .filter(StageMaster.parallel_with_ma == True, StageMaster.active_status == True)  # noqa: E712
               .order_by(StageMaster.id).all()):
        clients = [client_code_key(c) for c in (st.clients or []) if c]
        if not clients or (key and key in clients):
            out.append(st)
    return out


def owner_of(db: Session, project: Project, stage) -> Optional[str]:
    u = stage_service.stage_owner_user(db, stage, project_code=project.project_code, client=project.division_code)
    return u.username if u else None


# ── state ──────────────────────────────────────────────────────────────────────────────────────────────────

def _all(project: Project) -> dict[str, Any]:
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    raw = fd.get("parallel_stages")
    return dict(raw) if isinstance(raw, dict) else {}


def batch_states(project: Project, batch_no: int) -> dict[str, dict[str, Any]]:
    raw = _all(project).get(str(int(batch_no or 1)))
    return {k: dict(v) for k, v in (raw or {}).items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


def get_state(project: Project, batch_no: int, stage: str) -> Optional[dict[str, Any]]:
    return batch_states(project, batch_no).get(stage)


def has_any(project: Project) -> bool:
    return any(batch_states(project, int(k)) for k in _all(project) if str(k).isdigit())


def _save(project: Project, batch_no: int, stage: str, state: dict[str, Any]) -> None:
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    allst = dict(fd.get("parallel_stages") or {}) if isinstance(fd.get("parallel_stages"), dict) else {}
    b = dict(allst.get(str(int(batch_no))) or {})
    b[stage] = state
    allst[str(int(batch_no))] = b
    fd["parallel_stages"] = allst
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:  # noqa: BLE001
        pass


def is_open(state: Optional[dict]) -> bool:
    return bool(state) and state.get("status") != "done"


def blocks_planning(state: Optional[dict]) -> bool:
    return is_open(state) and not (state or {}).get("override")


def _sd_label(batch_no: int) -> str:
    return "Inputs" if int(batch_no) == 1 else f"Inputs B{int(batch_no)}"


def workflow_stage_names(db: Session, kind: str) -> list[str]:
    """Workflow stages that are this kind's assessment (skipped when it ran before the workflow)."""
    rx = KINDS[kind]["wf_re"]
    names = {r[0] for r in db.query(WorkflowMaster.stage_name).distinct().all() if r[0]}
    return sorted(n for n in names if rx.search(n))


def add_skipped(db: Session, project: Project, skipped: dict[str, list[str]]) -> dict[str, list[str]]:
    """Add the workflow copies of the parallel stages that ran (any batch) to their tracks' skipped lists."""
    kinds = {s.get("kind") for k in _all(project) if str(k).isdigit() for s in batch_states(project, int(k)).values()}
    out = dict(skipped or {})
    for kind in sorted(k for k in kinds if k in KINDS):
        names = workflow_stage_names(db, kind)
        for track in KINDS[kind]["tracks"]:
            cur = list(out.get(track) or [])
            cur += [n for n in names if n not in cur]
            if cur:
                out[track] = cur
    return out


def _apply_skips(db: Session, project: Project) -> None:
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    fd["skipped_stages"] = add_skipped(db, project, dict(fd.get("skipped_stages") or {}))
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:  # noqa: BLE001
        pass


# ── start (inputs sent to MA) ──────────────────────────────────────────────────────────────────────────────

def start_tasks(db: Session, project: Project, *, batch_no: int, actor_username: str = "system",
                only: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Create this batch's parallel tasks. ``only``: the stage names the PM kept ticked (None = all of the
    client's; [] = none). Idempotent per batch and stage. Only the Project launch (batch 1): later batches
    (Batch 1, Batch 2 … in the UI) go to MA only."""
    from app.services.ma_intake import fixed_ma_due
    if int(batch_no or 1) != 1:
        return []
    wanted = None if only is None else {s.strip().lower() for s in only if s and s.strip()}
    created = []
    for stage in stages_for(db, project):
        if wanted is not None and stage.stage_name.lower() not in wanted:
            continue
        existing = get_state(project, batch_no, stage.stage_name)
        if existing:
            created.append(existing)
            continue
        due_dt = fixed_ma_due()  # 2 working days, like MA
        owner = owner_of(db, project, stage)
        now = datetime.now(timezone.utc)
        label = _sd_label(batch_no)
        if stage_service.get_detail(db, project.project_code, label, stage.stage_name) is None:
            sd = StageDetail(
                client=project.division_code or "", project=project.project_code, chapters=label,
                project_manager_name=project.project_manager, assignee_name=owner,
                planned_start_date=now, planned_end_date=max(due_dt, now),
                actual_start_date=now if owner else None, stage_name=stage.stage_name, workflow="",
                complexity_level=getattr(project, "composition", None) or "Medium", stage_level=1,
                stage_status="In-progress",
                custody_status=custody.IN_PROGRESS if owner else custody.UNASSIGNED,
                assigned_by=actor_username if owner else None,
                priority=getattr(project, "priority", None) or "Normal", history=[],
            )
            custody.record_event(sd, "assign" if owner else "arrived", actor_username, to_status=sd.custody_status,
                                 extra={"assignee": owner, "inputs_chapter": label, "parallel_with_ma": True}, at=now)
            db.add(sd)
            db.flush()
        state = {
            "batch_no": int(batch_no), "stage": stage.stage_name, "kind": kind_of(stage.stage_name),
            "owner": owner, "due": due_dt.date().isoformat(), "status": "open",
            "started_at": now.isoformat(), "started_by": actor_username,
            "files": {}, "summary": {}, "attachments": [],
        }
        _save(project, batch_no, stage.stage_name, state)
        created.append(state)
    if created:
        _apply_skips(db, project)
    return created


# ── the owner's form ───────────────────────────────────────────────────────────────────────────────────────

def batch_files(db: Session, project: Project, batch_no: int, kind: str) -> list[dict[str, Any]]:
    """The batch's files this kind reads (the same rows MA maps): text files for CE, art files for Art."""
    from app.services import ma_intake
    state, _ = ma_intake.inputs_batch_state(project, batch_no)
    out = []
    for row in state.get("draft") or []:
        if row.get("not_needed") or row.get("file_id") is None:
            continue
        name = str(row.get("filename") or row.get("original_filename") or "")
        ext = os.path.splitext(name)[1].lstrip(".").lower()
        rtype = str(row.get("type") or "")
        if kind == "art":
            if not (rtype == "Art" or (rtype not in ("Manuscript", "Sample", "Design", "Cover") and ext in ART_EXT)):
                continue
        else:
            if rtype in ("Art", "Design", "Cover") or not (rtype in ("Manuscript", "Sample") or ext in TEXT_EXT):
                continue
        chapter = ""
        if rtype in ("Manuscript", "Sample", "Art") and (row.get("nn") or row.get("part") not in (None, "", "CH")):
            try:
                chapter = ma_intake._resolve_chapter_number(row)[0]
            except Exception:  # noqa: BLE001
                chapter = ""
        out.append({"file_id": int(row["file_id"]), "filename": name, "chapter": chapter or None})
    return out


def view(db: Session, project: Project, batch_no: int, stage: str) -> dict[str, Any]:
    from app.services import ma_intake
    st = get_state(project, batch_no, stage) or {}
    kind = st.get("kind") or kind_of(stage)
    cfg = KINDS[kind]
    saved = st.get("files") or {}
    files = []
    for f in batch_files(db, project, batch_no, kind):
        a = saved.get(str(f["file_id"])) or {}
        files.append({**f, "level": a.get("level"), "pages": a.get("pages"), "notes": a.get("notes") or ""})
    ma_state, _ = ma_intake.inputs_batch_state(project, batch_no)
    sd = stage_service.get_detail(db, project.project_code, _sd_label(batch_no), stage)
    return {
        "stage": stage, "kind": kind, "batch_no": batch_no,
        "assignee": sd.assignee_name if sd is not None else st.get("owner"),
        "file_label": cfg["file_label"], "file_levels": cfg["file_levels"], "summary_levels": cfg["summary_levels"],
        "summary_fields": cfg["summary_fields"],
        "owner": st.get("owner"), "due": st.get("due"), "status": st.get("status"),
        "completed_at": st.get("completed_at"), "completed_by": st.get("completed_by"),
        "override": st.get("override"), "summary": st.get("summary") or {},
        "attachments": [{k: a.get(k) for k in ("name", "by", "at")} for a in st.get("attachments") or []],
        "files": files, "ma_step": ma_state.get("step") or "analysis",
        "level_counts": {lv: sum(1 for f in files if f["level"] == lv) for lv in cfg["file_levels"]},
    }


def _pick(value: Any, allowed: list[str]) -> Optional[str]:
    s = str(value or "").strip().lower()
    return next((a for a in allowed if a.lower() == s), None)


def _need(project: Project, batch_no: int, stage: str) -> dict[str, Any]:
    st = get_state(project, batch_no, stage)
    if not st:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No {stage} for this batch.")
    return st


def save_draft(project: Project, batch_no: int, stage: str, *, files: Optional[dict] = None,
               summary: Optional[dict] = None, actor: str = "system") -> dict[str, Any]:
    st = _need(project, batch_no, stage)
    if st.get("status") == "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{stage} is already completed.")
    cfg = KINDS[st.get("kind") or kind_of(stage)]
    if files is not None:
        cur = dict(st.get("files") or {})
        for fid, a in (files or {}).items():
            a = a or {}
            try:
                pages = int(a["pages"]) if a.get("pages") not in (None, "") else None
            except (TypeError, ValueError):
                pages = None
            cur[str(int(fid))] = {"level": _pick(a.get("level"), cfg["file_levels"]), "pages": pages,
                                  "notes": str(a.get("notes") or "").strip()[:1000]}
        st["files"] = cur
    if summary is not None:
        s = dict(st.get("summary") or {})
        if "level" in summary:
            s["level"] = _pick(summary.get("level"), cfg["summary_levels"])
        for k in cfg["summary_fields"]:
            if k not in summary:
                continue
            if k in ("pages_per_day", "art_count"):
                try:
                    s[k] = int(summary[k]) if summary[k] not in (None, "") else None
                except (TypeError, ValueError):
                    s[k] = None
            else:
                s[k] = str(summary.get(k) or "").strip()[:2000]
        st["summary"] = s
    st["updated_by"] = actor
    st["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save(project, batch_no, stage, st)
    return st


def attachment_dir(project: Project, batch_no: int, stage: str) -> str:
    from app.services import file_service
    return os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.project_code or project.code,
                        "Inputs", f"batch{int(batch_no)}", FOLDER, re.sub(r"[^\w\- ]+", "_", stage).strip())


def add_attachment(project: Project, batch_no: int, stage: str, *, name: str, path: str, actor: str) -> dict:
    st = _need(project, batch_no, stage)
    atts = [a for a in (st.get("attachments") or []) if a.get("name") != name]
    atts.append({"name": name, "path": path, "by": actor, "at": datetime.now(timezone.utc).isoformat()})
    st["attachments"] = atts
    _save(project, batch_no, stage, st)
    return st


def all_done(project: Project, batch_no: int) -> bool:
    return all(not is_open(s) for s in batch_states(project, batch_no).values())


def complete(db: Session, project: Project, batch_no: int, stage: str, *, actor: str = "system",
             send_mail: bool = True) -> dict[str, Any]:
    """Close the task: every file needs a level, and the summary an overall level."""
    st = _need(project, batch_no, stage)
    if st.get("status") == "done":
        return st
    kind = st.get("kind") or kind_of(stage)
    saved = st.get("files") or {}
    missing = [f["filename"] for f in batch_files(db, project, batch_no, kind)
               if not (saved.get(str(f["file_id"])) or {}).get("level")]
    if missing:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Give a {KINDS[kind]['file_label'].lower()} for every file: {', '.join(missing[:5])}"
                                   + (f" and {len(missing) - 5} more" if len(missing) > 5 else ""))
    if not (st.get("summary") or {}).get("level"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose the overall level.")
    now = stage_service.utc_now()
    sd = stage_service.get_detail(db, project.project_code, _sd_label(batch_no), stage)
    if sd is not None and sd.stage_status != "Completed":
        before = custody.effective_custody(sd)
        sd.stage_status = "Completed"
        sd.actual_end_date = now
        if sd.actual_start_date:
            sd.total_time_taken = (now - stage_service.as_utc(sd.actual_start_date)).total_seconds() / 3600.0
        due = stage_service.local_date(sd.planned_end_date)
        end_day = stage_service.local_date(now)
        sd.delayed = bool(due and end_day > due)
        sd.delay_days = (end_day - due).days if sd.delayed else 0
        custody.set_status(sd, custody.TRANSITIONED)
        custody.record_event(sd, "move_next", actor, from_status=before, to_status=custody.TRANSITIONED,
                             extra={"parallel_complete": True, "batch_no": int(batch_no)}, at=now)
    st["status"] = "done"
    st["completed_at"] = now.isoformat()
    st["completed_by"] = actor
    _save(project, batch_no, stage, st)
    db.commit()

    mailed = None
    if send_mail:
        from app.services import ma_intake
        ma_state, _ = ma_intake.inputs_batch_state(project, batch_no)
        # MA (and every other parallel stage) already done: this one closes it → "Ready for planning"
        if (ma_state.get("step") or "") == "done" and all_done(project, batch_no):
            try:
                mailed = send_ready_for_planning(db, project, batch_no)
            except Exception as exc:  # noqa: BLE001 — never break completion
                logger.warning("Ready-for-planning mail failed for %s: %s", project.project_code, exc)
    return {**st, "mailed": mailed}


def assign(db: Session, project: Project, batch_no: int, stage: str, *, assignee: Optional[str],
           actor: str) -> dict[str, Any]:
    """Like the MA batch: the stage owner gives the task to a person of the stage's team (Stage Management roles),
    who fills it in and completes it. None = back to Unassigned."""
    st = _need(project, batch_no, stage)
    if st.get("status") == "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{stage} is already completed.")
    assignee = (assignee or "").strip() or None
    if assignee:
        person = stage_service.validate_assignee(db, assignee)
        stage_service.ensure_role_allowed(db, person, stage)
    sd = stage_service.get_detail(db, project.project_code, _sd_label(batch_no), stage)
    if sd is not None:
        now = stage_service.utc_now()
        before = custody.effective_custody(sd)
        old = sd.assignee_name
        sd.assignee_name = assignee
        if assignee and not sd.actual_start_date:
            sd.actual_start_date = now
        after = custody.IN_PROGRESS if assignee else custody.UNASSIGNED
        custody.set_status(sd, after)
        sd.assigned_by = actor if assignee else sd.assigned_by
        custody.record_event(sd, "assign" if assignee else "unassign", actor, from_status=before, to_status=after,
                             extra={"assignee": assignee, "previous_assignee": old, "batch_no": int(batch_no)}, at=now)
    st["assignee"] = assignee
    _save(project, batch_no, stage, st)
    return st


def record_override(project: Project, batch_no: int, stage: str, *, reason: str, actor: str) -> dict[str, Any]:
    """The PM approves without this stage's result: kept with the reason; the task stays open."""
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Give a reason to approve before the assessment is done.")
    st = _need(project, batch_no, stage)
    st["override"] = {"by": actor, "at": datetime.now(timezone.utc).isoformat(), "reason": reason[:1000]}
    _save(project, batch_no, stage, st)
    return st


def blocking(db: Session, project: Project, chapters: set[str]) -> list[dict[str, Any]]:
    """Open parallel stages (no override) whose batch has any of these new chapters in the stage's track."""
    from app.services import ma_intake
    out = []
    for key in _all(project):
        if not str(key).isdigit():
            continue
        b_state, _ = ma_intake.inputs_batch_state(project, int(key))
        created = {str(c) for c in (b_state.get("created_chapters") or [])}
        if int(key) == 1 and not created:
            created = set(chapters)  # the first batch before chapters were recorded: the whole launch
        for stage, st in batch_states(project, int(key)).items():
            if not blocks_planning(st):
                continue
            tracks = KINDS[st.get("kind") or kind_of(stage)]["tracks"]
            hit = {c for c in created & chapters if stage_service.chapter_track(c) in tracks}
            if hit:
                out.append({"batch_no": int(key), **st, "chapters": sorted(hit)})
    return out


def check_planning(db: Session, project: Project, new_chapters: set[str], *, override_reason: Optional[str],
                   actor: str) -> None:
    """409 when new chapters wait for an open parallel stage and the PM gave no reason."""
    new_chapters = {c for c in new_chapters if stage_service.chapter_track(c) not in ("support", "intake")}
    if not new_chapters or not has_any(project):
        return
    blocked = blocking(db, project, new_chapters)
    if not blocked:
        return
    if override_reason and override_reason.strip():
        for b in blocked:
            record_override(project, b["batch_no"], b["stage"], reason=override_reason, actor=actor)
        return
    names = ", ".join(f"{b['stage']} ({stage_service.batch_display(b['batch_no'])})" for b in blocked)
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "PARALLEL_STAGE_OPEN",
                "message": f"Still open: {names}. Wait for it, or approve with a reason.",
                "stages": [{"stage": b["stage"], "batch_no": b["batch_no"], "owner": b.get("owner"),
                            "due": b.get("due"), "chapters": b["chapters"]} for b in blocked]},
    )


# ── mails ──────────────────────────────────────────────────────────────────────────────────────────────────

def summary_text(st: dict[str, Any]) -> str:
    s = st.get("summary") or {}
    bits = [s.get("level") or "",
            f"{s['pages_per_day']} pages/day" if s.get("pages_per_day") else "",
            f"{s['art_count']} art" if s.get("art_count") else "",
            s.get("style") or "", s.get("language") or ""]
    return " · ".join(b for b in bits if b)


def mail_lines(db: Session, project: Project, batch_no: int) -> list[str]:
    """For the MA completed mail: each parallel stage, done or still open."""
    from app.domains.workflow.api_v1 import _first_name_of
    out = []
    for stage, st in batch_states(project, batch_no).items():
        if st.get("status") == "done":
            who = _first_name_of(db, st.get("completed_by")) or st.get("completed_by") or ""
            txt = summary_text(st)
            out.append(f"{stage}: done by {who}{f' ({txt})' if txt else ''}.")
        else:
            who = _first_name_of(db, st.get("owner")) or st.get("owner") or "not assigned"
            out.append(f"{stage} is still open ({who}, due {st.get('due')}); planning waits for it.")
    return out


def owner_emails(db: Session, project: Project, batch_no: int) -> list[str]:
    """Owners of this batch's parallel stages: added to the "Manuscript Analysis Triggered" mail."""
    return _emails(db, [st.get("owner") for st in batch_states(project, batch_no).values()])


def trigger_rows(db: Session, project: Project, batch_no: int) -> list[tuple[str, str]]:
    """Detail rows for the MA triggered mail: who does what, on the same files, by when."""
    from app.domains.workflow.api_v1 import _first_name_of
    rows = []
    for stage, st in batch_states(project, batch_no).items():
        who = _first_name_of(db, st.get("owner")) or st.get("owner") or "not assigned"
        what = "text files" if (st.get("kind") or kind_of(stage)) == "ce" else "art files"
        rows.append((f"{stage} (parallel)", f"{who} · the same {what} · due {st.get('due')}"))
    return rows


def _emails(db: Session, usernames: list[Optional[str]]) -> list[str]:
    from app.domains.auth.models import User
    out = []
    for u in usernames:
        if not u:
            continue
        row = db.query(User).filter(User.username == u).first()
        if row and row.email and row.email not in out:
            out.append(row.email)
    return out


def send_ready_for_planning(db: Session, project: Project, batch_no: int) -> Optional[dict]:
    """To the PM when the last parallel stage finishes after MA: the batch is ready for planning."""
    from app.domains.notifications.email_service import send_email
    from app.domains.workflow.api_v1 import _details_table, _first_name_of, _project_pm_contacts, _wrap_event_html
    from app.services import ma_intake
    ma_state, _ = ma_intake.inputs_batch_state(project, batch_no)
    pm_email, _, hybrid = _project_pm_contacts(db, project)
    to = [e for e in (pm_email, hybrid) if e]
    if not to:
        return None
    states = batch_states(project, batch_no)
    by = _first_name_of(db, ma_state.get("completed_by")) if ma_state.get("completed_by") else ""
    rows = [("Manuscript Analysis", f"done{' by ' + by if by else ''} · {len(ma_state.get('created_chapters') or [])} chapters")]
    for stage, st in states.items():
        s = st.get("summary") or {}
        who = _first_name_of(db, st.get("completed_by")) or st.get("completed_by") or ""
        rows.append((stage, f"done by {who}{' · ' + summary_text(st) if summary_text(st) else ''}"))
        if s.get("queries"):
            rows.append((f"{stage} · queries", s["queries"]))
        if st.get("attachments"):
            rows.append((f"{stage} · files", ", ".join(a.get("name", "") for a in st["attachments"])))
    batch = stage_service.batch_display(batch_no)
    subject = f"{project.client_name or ''} - {project.project_code} : {batch} Ready for planning".strip(" -")
    tbl_html, tbl_text = _details_table(rows)
    html_body = _wrap_event_html(subject, project.project_code, project.client_name or "", tbl_html, color="#065f46")
    cc = [e for e in _emails(db, [st.get("owner") for st in states.values()]) if e not in to]
    send_email(to_email=", ".join(to), subject=subject, text_body=tbl_text, html_body=html_body, cc_emails=cc or None)
    return {"to": to, "cc": cc, "subject": subject}

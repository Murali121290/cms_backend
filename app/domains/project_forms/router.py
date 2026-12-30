"""/api/v2 — Project Instruction Sheet + Query Form.

  GET    /project-forms/meta                              form stages, chains, categories
  GET    /projects/{ref}/instructions                     the sheet (+ acknowledgements)          {ref} = id or code
  POST   /projects/{ref}/instructions                     add (PM)            publish=true → NEW
  PATCH  /instructions/{iid}                              edit (PM)           published → version+1, CHANGED
  DELETE /instructions/{iid}                              remove (PM)
  POST   /projects/{ref}/instructions/publish             publish all drafts (PM)
  POST   /projects/{ref}/instructions/draft-from-po       (re)draft from the parsed PO (PM)
  POST   /projects/{ref}/instructions/copy-from           copy another project's instructions as drafts (PM)
  POST   /instructions/{iid}/attachment · GET             attach / download a file
  GET    /projects/{ref}/instructions/export.xlsx
  GET    /projects/{ref}/work-panel?chapter=&stage=       what the Start-work popup shows
  POST   /projects/{ref}/instructions/ack                 acknowledge (the assignee)
  GET    /work-gate/mine                                  my in-progress chapters waiting on the popup
  GET    /projects/{ref}/queries · POST                   list / raise
  POST   /queries/{qid}/respond · /escalate               the receiving stage
  POST   /projects/{ref}/queries/send                     PM → customer (email + xlsx)
  POST   /queries/{qid}/resolve · /add-to-instructions    PM
  POST   /queries/{qid}/attachment · GET
  GET    /projects/{ref}/queries/export.xlsx
  GET|PUT /project-forms/routes · /stage-map · /po-rules  setup (Admin / manager); ?workflow= → its groups
  GET    /projects/{ref}/form-groups                      the project's own stage groups (Track › Group, PM)
"""
from __future__ import annotations

import os
import re
import shutil
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.models import User
from app.domains.project_forms import groups as G, po_rules, service as svc, stages as fs
from app.domains.project_forms.models import PoInstructionRule, ProjectInstruction, ProjectQuery
from app.domains.projects.models import Project
from app.domains.workflow import access

router = APIRouter(tags=["Instructions · Queries"])


def _project(db: Session, ref: str) -> Project:
    q = db.query(Project)
    p = q.filter(Project.id == int(ref)).first() if str(ref).isdigit() else None
    p = p or q.filter(Project.project_code == str(ref)).first()
    if not p:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return p


def _project_by_code(db: Session, code: str) -> Project:
    return _project(db, code)


def is_pm(db: Session, user: User, project: Project) -> bool:
    return access.can_send_inputs(db, user, project)


def _ensure_pm(db: Session, user: User, project: Project, action: str) -> None:
    if not is_pm(db, user, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Only the project's PM, a Manager or an Admin can {action}.")


def _ensure_setup(user: User) -> None:
    if not (access.is_admin(user) or access.is_manager_level(user)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an Admin or a Manager can change this.")


def _instruction(db: Session, iid: int) -> ProjectInstruction:
    i = db.get(ProjectInstruction, iid)
    if not i or i.deleted:
        raise HTTPException(status_code=404, detail="Instruction not found.")
    return i


def _query(db: Session, qid: int) -> ProjectQuery:
    q = db.get(ProjectQuery, qid)
    if not q:
        raise HTTPException(status_code=404, detail="Query not found.")
    return q


def _save_upload(project: Project, sub: str, upload: UploadFile) -> tuple[str, str]:
    from app.services import file_service
    name = re.sub(r"[^\w.\- ()]+", "_", os.path.basename(upload.filename or "attachment"))[:200] or "attachment"
    folder = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.project_code, sub)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        path = f"{base} ({n}){ext}"
        n += 1
    with open(path, "wb") as out:
        shutil.copyfileobj(upload.file, out)
    return path, os.path.basename(path)


def _xlsx_response(data: bytes, filename: str) -> Response:
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ── meta ─────────────────────────────────────────────────────────────────────────────────────

@router.get("/project-forms/meta")
def meta(user: User = Depends(access.require_workflow_actor)):
    return {"form_stages": fs.FORM_STAGES, "all": fs.ALL, "chains": fs.CHAINS, "categories": list(svc.CATEGORIES),
            "sources": list(svc.SOURCES), "priorities": list(svc.PRIORITIES)}


# ── instructions ─────────────────────────────────────────────────────────────────────────────

class InstructionIn(BaseModel):
    form_stage: str = fs.ALL
    text: str
    source: str = "PM"
    reference: Optional[str] = None
    chapters: Optional[list[str] | str] = None
    priority: str = "Normal"
    publish: bool = False


class InstructionPatch(BaseModel):
    form_stage: Optional[str] = None
    text: Optional[str] = None
    source: Optional[str] = None
    reference: Optional[str] = None
    chapters: Optional[list[str] | str] = None
    priority: Optional[str] = None


@router.get("/projects/{ref}/instructions")
def get_instructions(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    acks = svc.ack_map(db, p.project_code)
    rows = svc.list_instructions(db, p.project_code)
    pg = G.project_groups(db, p.project_code)
    fd = p.file_details if isinstance(p.file_details, dict) else {}
    return {"project_code": p.project_code, "can_edit": is_pm(db, user, p),
            "has_po": bool(fd.get("po_filename") or fd.get("po_template")),
            "instructions": [svc.serialize_instruction(i, acks, pg) for i in rows]}


@router.get("/projects/{ref}/form-groups")
def form_groups(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    """The project's own stage groups (Track › Group, PM-owned stages → PM, Index separate) the forms use."""
    p = _project(db, ref)
    pg = G.project_groups(db, p.project_code)
    # old fixed names (email "Suggest", the checklist, PO rules) → this project's rows
    legacy_map = {s: G.translate_legacy(s, pg)[0] for s in [fs.ALL] + fs.FORM_STAGES}
    return {"project_code": p.project_code, "legacy": pg.legacy, "all": fs.ALL, "groups": pg.as_list(),
            "legacy_map": legacy_map, "workflows": G.project_workflows(db, p.project_code)}


@router.post("/projects/{ref}/instructions")
def add_instruction(ref: str, body: InstructionIn, db: Session = Depends(database.get_db),
                    user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    _ensure_pm(db, user, p, "add instructions")
    i = svc.create_instruction(db, p.project_code, body.model_dump(), user.username, publish=body.publish)
    db.commit()
    return svc.serialize_instruction(i)


class InstructionBulkIn(BaseModel):
    rows: list[InstructionIn]


@router.post("/projects/{ref}/instructions/bulk")
def add_instructions_bulk(ref: str, body: InstructionBulkIn, db: Session = Depends(database.get_db),
                          user: User = Depends(access.require_workflow_actor)):
    """The PM's hand-built drafts (stage checklist / pasted email / attachment rows) in one go."""
    p = _project(db, ref)
    _ensure_pm(db, user, p, "add instructions")
    out = [svc.create_instruction(db, p.project_code, r.model_dump(), user.username, publish=r.publish) for r in body.rows]
    db.commit()
    return {"created": len(out)}


@router.patch("/instructions/{iid}")
def patch_instruction(iid: int, body: InstructionPatch, db: Session = Depends(database.get_db),
                      user: User = Depends(access.require_workflow_actor)):
    i = _instruction(db, iid)
    _ensure_pm(db, user, _project_by_code(db, i.project_code), "edit instructions")
    svc.update_instruction(db, i, body.model_dump(exclude_unset=True), user.username)
    db.commit()
    return svc.serialize_instruction(i)


@router.delete("/instructions/{iid}")
def delete_instruction(iid: int, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    i = _instruction(db, iid)
    _ensure_pm(db, user, _project_by_code(db, i.project_code), "remove instructions")
    if i.status == "Draft":
        db.delete(i)
    else:
        i.deleted = True
        i.updated_by = user.username
    db.commit()
    return {"ok": True}


class RemoveIn(BaseModel):
    ids: list[int] = []
    source: Optional[str] = None     # "PO": every row that came from the PO


@router.post("/projects/{ref}/instructions/remove")
def remove_instructions(ref: str, body: RemoveIn, db: Session = Depends(database.get_db),
                        user: User = Depends(access.require_workflow_actor)):
    """PM / Admin: remove several rows at once (selected ids, or everything drafted from the PO).
    Drafts are deleted; published rows are hidden (kept for the acknowledgement history)."""
    p = _project(db, ref)
    _ensure_pm(db, user, p, "remove instructions")
    rows = [i for i in svc.list_instructions(db, p.project_code)
            if i.id in set(body.ids) or (body.source and i.source == body.source)]
    for i in rows:
        if i.status == "Draft":
            db.delete(i)
        else:
            i.deleted = True
            i.updated_by = user.username
    db.commit()
    return {"removed": len(rows)}


@router.post("/projects/{ref}/instructions/publish")
def publish(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    _ensure_pm(db, user, p, "publish instructions")
    n = svc.publish_drafts(db, p.project_code, user.username)
    db.commit()
    return {"published": n}


@router.post("/projects/{ref}/instructions/draft-from-po")
def redraft(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    _ensure_pm(db, user, p, "draft instructions")
    n = svc.draft_from_po(db, p, user.username, force=True)
    db.commit()
    return {"drafted": n}


class CopyIn(BaseModel):
    from_project: str
    ids: Optional[list[int]] = None


@router.post("/projects/{ref}/instructions/copy-from")
def copy_from(ref: str, body: CopyIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    _ensure_pm(db, user, p, "copy instructions")
    src = _project(db, body.from_project)
    if src.id == p.id:
        raise HTTPException(status_code=422, detail="Pick another project.")
    n = svc.copy_instructions(db, p.project_code, src.project_code, body.ids, user.username)
    db.commit()
    return {"copied": n}


@router.post("/instructions/{iid}/attachment")
def attach_instruction(iid: int, file: UploadFile = File(...), db: Session = Depends(database.get_db),
                       user: User = Depends(access.require_workflow_actor)):
    i = _instruction(db, iid)
    p = _project_by_code(db, i.project_code)
    _ensure_pm(db, user, p, "attach files")
    i.attachment_path, i.attachment_name = _save_upload(p, "instructions", file)
    db.commit()
    return svc.serialize_instruction(i)


@router.get("/instructions/{iid}/attachment")
def download_instruction_attachment(iid: int, db: Session = Depends(database.get_db),
                                    user: User = Depends(access.require_workflow_actor)):
    i = _instruction(db, iid)
    if not i.attachment_path or not os.path.isfile(i.attachment_path):
        raise HTTPException(status_code=404, detail="No attachment.")
    return FileResponse(i.attachment_path, filename=i.attachment_name or os.path.basename(i.attachment_path))


@router.get("/projects/{ref}/instructions/export.xlsx")
def export_instructions(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    return _xlsx_response(svc.instructions_xlsx(db, p.project_code), f"{p.project_code}_instructions.xlsx")


# ── the Start-work popup ─────────────────────────────────────────────────────────────────────

@router.get("/projects/{ref}/form-chapters")
def form_chapters(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    return {"chapters": svc.form_chapters(db, p.project_code)}


@router.get("/projects/{ref}/work-panel")
def work_panel(ref: str, chapter: str = Query(...), stage: str = Query(...), next_stage: Optional[str] = Query(None),
               db: Session = Depends(database.get_db),
               user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    code, ch = p.project_code, svc.norm_chapter(chapter)
    pg = G.project_groups(db, code)
    wf = svc.chapter_workflow(db, code, ch)
    form = svc.stage_form(db, code, ch, stage, pg, wf)
    nxt = svc.stage_form(db, code, ch, next_stage, pg, wf) if next_stage else None
    done = svc._acked_keys(db, code, ch, user.username)
    rel = svc.relevant(db, code, ch, form, pg)
    qs = [q for q in svc.list_queries(db, code) if q.chapter == ch]
    return {
        "project_code": code, "project_id": p.id, "chapter": ch, "label": fs.chapter_label(code, ch),
        "stage_name": stage, "form_stage": form, "form_stage_label": pg.label(form), "legacy": pg.legacy,
        "groups": pg.as_list(),
        # PM stages need no acknowledgement (the PM owns the sheet): shown as read
        "instructions": [{**svc.serialize_instruction(i, None, pg), "acked": form == fs.PM or (i.id, i.version) in done}
                         for i in rel],
        # its own + those routed to this chapter record (manuscript CH 01 → "Ch 01 - Art" / "Book 00 - Art" / "Design")
        "incoming": [svc.serialize_query(q, pg) for q in svc.incoming_for(db, code, ch, form, pg)],
        "raised": [svc.serialize_query(q, pg) for q in qs if form and G.matches(q.from_stage, form, pg)],
        "allowed_to": svc.allowed_targets(db, form, ch, pg=pg),
        # the team the chapter moves to next (move flow: default "To" for a new query)
        "next_form_stage": nxt, "next_form_stage_label": pg.label(nxt) if nxt else None,
        "gate": svc.gate(db, code, ch, stage, user.username),
        "is_pm": is_pm(db, user, p),
    }


class AckIn(BaseModel):
    chapter: str
    stage_name: str


@router.post("/projects/{ref}/instructions/ack")
def ack(ref: str, body: AckIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    form = svc.stage_form(db, p.project_code, body.chapter, body.stage_name)
    n = svc.acknowledge(db, p.project_code, body.chapter, body.stage_name, form, user.username)
    db.commit()
    return {"acknowledged": n, "gate": svc.gate(db, p.project_code, body.chapter, body.stage_name, user.username)}


@router.get("/work-gate/mine")
def my_gates(db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    """My in-progress chapters that still need the popup (unacknowledged instructions or open queries)."""
    from app.domains.workflow.models import StageDetail
    rows = (db.query(StageDetail.project, StageDetail.chapters, StageDetail.stage_name)
            .filter(StageDetail.assignee_name == user.username, StageDetail.custody_status == "in_progress").all())
    codes = {r[0] for r in rows}
    if not codes:
        return {"items": []}
    from app.domains.project_forms.models import ProjectInstruction as PI, ProjectQuery as PQ
    active = {c for (c,) in db.query(PI.project_code).filter(PI.project_code.in_(codes), PI.status == "Published").distinct()}
    active |= {c for (c,) in db.query(PQ.project_code).filter(PQ.project_code.in_(codes), PQ.status == "Open").distinct()}
    out = []
    for code, ch, stage in rows:
        if code not in active:
            continue
        g = svc.gate(db, code, ch, stage, user.username)
        if g["blocked"]:
            out.append({"project_code": code, "chapter": ch, "stage_name": stage, "label": fs.chapter_label(code, ch), **g})
    return {"items": out}


# ── queries ──────────────────────────────────────────────────────────────────────────────────

class QueryIn(BaseModel):
    chapter: str
    from_stage: str
    to_stage: str
    text: str
    location: Optional[str] = None
    category: Optional[str] = None


@router.get("/projects/{ref}/queries")
def get_queries(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    pg = G.project_groups(db, p.project_code)
    return {"project_code": p.project_code, "is_pm": is_pm(db, user, p), "customer_contact": p.customer_contact,
            "queries": [svc.serialize_query(q, pg) for q in svc.list_queries(db, p.project_code)]}


@router.post("/projects/{ref}/queries")
def post_query(ref: str, body: QueryIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    q = svc.raise_query(db, p.project_code, body.model_dump(), user.username)
    db.commit()
    return svc.serialize_query(q)


class TextIn(BaseModel):
    text: Optional[str] = None


def _can_remove_query(db: Session, user: User, q: ProjectQuery) -> bool:
    """PM / Hybrid PM / Admin: any query. Whoever raised it: their own, while still Open (nobody acted on it)."""
    if is_pm(db, user, _project_by_code(db, q.project_code)):
        return True
    if q.raised_by != user.username:
        return False
    # Raised straight to the PM (e.g. from the MA page): theirs to remove until the PM sends it on.
    if q.status == "WithPM" and not q.escalated_from and not q.sent_at:
        return True
    return q.status == "Open"


def _drop_query(db: Session, q: ProjectQuery) -> None:
    if q.attachment_path:
        try:
            os.remove(q.attachment_path)
        except OSError:
            pass
    db.delete(q)


@router.delete("/queries/{qid}")
def delete_query(qid: int, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = _query(db, qid)
    if not _can_remove_query(db, user, q):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the PM / Admin can remove this query (the person who raised it can, until someone acts on it).")
    _drop_query(db, q)
    db.commit()
    return {"ok": True}


class RemoveQueriesIn(BaseModel):
    ids: list[int]


@router.post("/projects/{ref}/queries/remove")
def remove_queries(ref: str, body: RemoveQueriesIn, db: Session = Depends(database.get_db),
                   user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    qs = db.query(ProjectQuery).filter(ProjectQuery.project_code == p.project_code, ProjectQuery.id.in_(body.ids or [-1])).all()
    refused = [f"{fs.chapter_label(q.project_code, q.chapter)} Q{q.query_no}" for q in qs if not _can_remove_query(db, user, q)]
    if refused:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can't remove: " + ", ".join(refused) + ".")
    for q in qs:
        _drop_query(db, q)
    db.commit()
    return {"removed": len(qs)}


@router.post("/queries/{qid}/respond")
def respond(qid: int, body: TextIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = svc.respond(db, _query(db, qid), body.text or "", user.username)
    db.commit()
    return svc.serialize_query(q)


@router.post("/queries/{qid}/escalate")
def escalate(qid: int, body: TextIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = svc.escalate(db, _query(db, qid), body.text, user.username)
    db.commit()
    return svc.serialize_query(q)


class SendIn(BaseModel):
    ids: list[int]
    to_email: Optional[str] = None
    cc: Optional[list[str]] = None


@router.post("/projects/{ref}/queries/send")
def send(ref: str, body: SendIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    _ensure_pm(db, user, p, "send queries to the customer")
    n = svc.send_to_customer(db, p, body.ids, body.to_email, body.cc, user.username, pm_email=getattr(user, "email", None))
    db.commit()
    return {"sent": n}


@router.post("/queries/{qid}/resolve")
def resolve(qid: int, body: TextIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = _query(db, qid)
    _ensure_pm(db, user, _project_by_code(db, q.project_code), "record the customer's answer")
    svc.resolve(db, q, body.text or "", user.username)
    db.commit()
    return svc.serialize_query(q)


class ToSheetIn(BaseModel):
    form_stage: str = fs.ALL


@router.post("/queries/{qid}/add-to-instructions")
def add_to_sheet(qid: int, body: ToSheetIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = _query(db, qid)
    _ensure_pm(db, user, _project_by_code(db, q.project_code), "add instructions")
    i = svc.add_answer_to_instructions(db, q, body.form_stage, user.username)
    db.commit()
    return {"query": svc.serialize_query(q), "instruction": svc.serialize_instruction(i)}


@router.post("/queries/{qid}/attachment")
def attach_query(qid: int, file: UploadFile = File(...), db: Session = Depends(database.get_db),
                 user: User = Depends(access.require_workflow_actor)):
    q = _query(db, qid)
    if q.raised_by != user.username and not is_pm(db, user, _project_by_code(db, q.project_code)):
        raise HTTPException(status_code=403, detail="Only the person who raised the query or the PM can attach files.")
    q.attachment_path, q.attachment_name = _save_upload(_project_by_code(db, q.project_code), "queries", file)
    db.commit()
    return svc.serialize_query(q)


@router.get("/queries/{qid}/attachment")
def download_query_attachment(qid: int, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    q = _query(db, qid)
    if not q.attachment_path or not os.path.isfile(q.attachment_path):
        raise HTTPException(status_code=404, detail="No attachment.")
    return FileResponse(q.attachment_path, filename=q.attachment_name or os.path.basename(q.attachment_path))


@router.get("/projects/{ref}/queries/export.xlsx")
def export_queries(ref: str, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    p = _project(db, ref)
    return _xlsx_response(svc.queries_xlsx(db, p.project_code), f"{p.project_code}_queries.xlsx")


# ── setup: routes matrix, stage map, PO rules ────────────────────────────────────────────────

@router.get("/project-forms/workflows")
def list_workflows(db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    """Shared workflows (not project copies) for the setup pages' workflow picker."""
    from app.domains.workflow.models import WorkflowMaster as W
    rows = (db.query(W.workflow_name, W.track).filter(W.project_code.is_(None), W.active_status.is_(True))
            .distinct().order_by(W.workflow_name).all())
    seen, out = set(), []
    for name, track in rows:
        if name not in seen:
            seen.add(name)
            out.append({"workflow": name, "track": track})
    return {"workflows": out}


@router.get("/project-forms/routes")
def get_routes(workflow: Optional[str] = Query(None), db: Session = Depends(database.get_db),
               user: User = Depends(access.require_workflow_actor)):
    """The From → To matrix. With ?workflow= it lists that workflow's groups (+ PM); without, the old fixed list."""
    pg = G.workflow_groups(db, workflow) if workflow else None
    frm, to = svc.route_keys(pg)
    return {"from": frm, "to": to, "matrix": svc.route_matrix(db, pg), "workflow": workflow,
            "groups": pg.as_list() if pg is not None else None, "legacy": pg is None or pg.legacy,
            "can_edit": access.is_admin(user) or access.is_manager_level(user)}


class RoutesIn(BaseModel):
    matrix: dict[str, dict[str, bool]]
    workflow: Optional[str] = None


@router.put("/project-forms/routes")
def put_routes(body: RoutesIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    _ensure_setup(user)
    pg = G.workflow_groups(db, body.workflow) if body.workflow else None
    svc.set_routes(db, body.matrix, pg)
    db.commit()
    return {"matrix": svc.route_matrix(db, pg)}


@router.get("/project-forms/stage-map")
def get_stage_map(workflow: Optional[str] = Query(None), db: Session = Depends(database.get_db),
                  user: User = Depends(access.require_workflow_actor)):
    """Every stage and its form row. With ?workflow= only that workflow's stages, resolved to its groups
    (Track › Group / PM / Index)."""
    from app.domains.workflow.models import StageMaster
    if workflow:
        pg = G.workflow_groups(db, workflow)
        from app.domains.workflow.stage_edits import ordered_rows
        names = [r.stage_name for r in ordered_rows(db, workflow)]
        sms = {s.stage_name: s for s in db.query(StageMaster).filter(StageMaster.stage_name.in_(names)).all()}
        rows = [sms[n] for n in names if n in sms]
        resolved = {s.stage_name: pg.stage_key.get((workflow, s.stage_name)) for s in rows}
        choices = [k for k in pg.keys]
    else:
        pg = None
        rows = db.query(StageMaster).order_by(StageMaster.stage_name).all()
        resolved = {s.stage_name: fs.form_stage_of(s) for s in rows}
        choices = list(fs.FORM_STAGES)
    return {"form_stages": choices, "workflow": workflow,
            "can_edit": access.is_admin(user) or access.is_manager_level(user),
            "stages": [{"stage_name": s.stage_name, "stage_group": s.stage_group, "override": s.form_stage,
                        "form_stage": resolved.get(s.stage_name),
                        "form_stage_label": pg.label(resolved.get(s.stage_name)) if pg else resolved.get(s.stage_name),
                        "pm_owned": access.owner_per_project(s)} for s in rows]}


class StageMapIn(BaseModel):
    overrides: dict[str, Optional[str]]   # stage_name → form stage ("" / null = back to the default)
    workflow: Optional[str] = None


@router.put("/project-forms/stage-map")
def put_stage_map(body: StageMapIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    _ensure_setup(user)
    from app.domains.workflow.models import StageMaster
    for name, form in body.overrides.items():
        s = db.query(StageMaster).filter(StageMaster.stage_name == name).first()
        if not s:
            continue
        form = (form or "").strip()
        # an old fixed form stage, PM, Index, or a group name (the project's group of that name is used)
        if form and (len(form) > 50 or form == fs.ALL):
            raise HTTPException(status_code=422, detail=f"Unknown form stage '{form}'.")
        s.form_stage = form or None
    db.commit()
    return get_stage_map(body.workflow, db, user)


@router.get("/project-forms/po-rules")
def get_po_rules(db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    rows = svc._po_rules(db)
    return {"stages": [fs.ALL] + fs.FORM_STAGES + [po_rules.IGNORE_STAGE],
            "can_edit": access.is_admin(user) or access.is_manager_level(user),
            "rules": [{"template": r.template, "field": r.field, "form_stage": r.form_stage} for r in rows]}


class RuleIn(BaseModel):
    template: str
    field: str
    form_stage: str


class RulesIn(BaseModel):
    rules: list[RuleIn]


@router.put("/project-forms/po-rules")
def put_po_rules(body: RulesIn, db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    _ensure_setup(user)
    allowed = {fs.ALL, po_rules.IGNORE_STAGE, *fs.FORM_STAGES}
    if not db.query(PoInstructionRule).first():   # first edit: save the defaults so the change sits on top of them
        for t, f, s in po_rules.DEFAULT_RULES:
            db.add(PoInstructionRule(template=t, field=f, form_stage=s))
        db.flush()
    for r in body.rules:
        if r.form_stage not in allowed:
            raise HTTPException(status_code=422, detail=f"Unknown stage '{r.form_stage}'.")
        row = db.query(PoInstructionRule).filter(PoInstructionRule.template == r.template,
                                                 PoInstructionRule.field == r.field).first()
        if row:
            row.form_stage = r.form_stage
        else:
            db.add(PoInstructionRule(template=r.template.strip(), field=r.field.strip(), form_stage=r.form_stage))
    db.commit()
    return get_po_rules(db, user)

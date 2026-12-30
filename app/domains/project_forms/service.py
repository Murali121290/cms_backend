"""Instruction Sheet + Query Form: business rules.

Instructions
    Draft → Published (version 1). Editing a published row raises its version and flags it CHANGED; a row
    added after publishing is flagged NEW. Each employee acknowledges, per chapter, every published
    instruction for "All stages" and for their form stage; a new version needs a new acknowledgement.
Queries
    A stage raises a query to a later stage or the PM (the From → To matrix, QueryRoute). The receiving
    stage answers it (Answered) or raises it to the PM (WithPM). The PM sends PM queries to the customer
    (Sent) and records the answer (Resolved); an answer can become a Client instruction.
Work gate
    Handing a chapter back / moving it on is refused while the assignee has unacknowledged instructions
    or queries sent to the chapter's current form stage are still Open.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timezone
from html import escape
from typing import Iterable, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.domains.project_forms import groups as G, po_rules, stages as fs
from app.domains.project_forms.models import (
    InstructionAck, PoInstructionRule, ProjectInstruction, ProjectQuery, QueryRoute,
)

SOURCES = ("Client", "PM", "PO")
PRIORITIES = ("Normal", "High")
QUERY_STATUSES = ("Open", "Answered", "WithPM", "Sent", "Resolved")
CATEGORIES = ("Missing reference", "Figure permission", "Style", "Content clarification", "Other",
              "Missing file", "Missing figure", "Numbering")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(v) -> Optional[str]:
    return v.isoformat() if v else None


def norm_chapter(c: Optional[str]) -> str:
    c = (c or "").strip()
    return c.zfill(2) if c.isdigit() else c


def _valid_stage(stage: str, allow_all: bool = True, pg: Optional["G.ProjectGroups"] = None) -> str:
    """A form row of this project: one of its stage groups (an old fixed name is translated), or All stages.
    Without `pg` (no project) the old fixed list."""
    stage = (stage or "").strip()
    if pg is not None and not pg.legacy:
        key = G.resolve_key(stage, pg, allow_all)
        if key:
            return key
    elif stage in fs.FORM_STAGES or (allow_all and stage == fs.ALL):
        return stage
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unknown stage '{stage}'.")


def _chapters(value) -> Optional[list[str]]:
    if value is None:
        return None
    if isinstance(value, str):
        value = [] if value.strip().casefold() in ("", "all") else re.split(r"[,\s]+", value)
    out = [norm_chapter(str(v)) for v in value if str(v).strip()]
    return out or None


# ── instructions ─────────────────────────────────────────────────────────────────────────────

def list_instructions(db: Session, code: str) -> list[ProjectInstruction]:
    return (db.query(ProjectInstruction)
            .filter(ProjectInstruction.project_code == code, ProjectInstruction.deleted.is_(False))
            .order_by(ProjectInstruction.id).all())


def _pg_of(row, pg):
    if pg is not None:
        return pg
    from sqlalchemy.orm import object_session
    sess = object_session(row)
    return G.project_groups(sess, row.project_code) if sess is not None else None


def serialize_instruction(i: ProjectInstruction, acks: Optional[dict] = None,
                          pg: Optional["G.ProjectGroups"] = None) -> dict:
    pg = _pg_of(i, pg)
    return {
        "id": i.id, "project_code": i.project_code, "form_stage": i.form_stage,
        "form_stage_label": pg.label(i.form_stage) if pg else i.form_stage, "text": i.text, "source": i.source,
        "reference": i.reference, "po_field": i.po_field, "chapters": i.chapters, "priority": i.priority,
        "attachment_name": i.attachment_name, "has_attachment": bool(i.attachment_path), "version": i.version,
        "status": i.status, "flag": i.flag, "created_by": i.created_by, "created_at": _iso(i.created_at),
        "updated_by": i.updated_by, "updated_at": _iso(i.updated_at),
        "acks": (acks or {}).get(i.id, []),
    }


def ack_map(db: Session, code: str) -> dict[int, list[dict]]:
    """instruction id → [{username, chapter, version, acked_at}] for the current version only."""
    rows = (db.query(InstructionAck, ProjectInstruction.version)
            .join(ProjectInstruction, ProjectInstruction.id == InstructionAck.instruction_id)
            .filter(InstructionAck.project_code == code).all())
    out: dict[int, list[dict]] = {}
    for a, ver in rows:
        if a.version == ver:
            out.setdefault(a.instruction_id, []).append(
                {"username": a.username, "chapter": a.chapter, "version": a.version, "acked_at": _iso(a.acked_at)})
    return out


def create_instruction(db: Session, code: str, data: dict, user: str, publish: bool = False) -> ProjectInstruction:
    text = (data.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Type the instruction.")
    src = data.get("source") or "PM"
    if src not in SOURCES:
        raise HTTPException(status_code=422, detail="Source must be Client, PM or PO.")
    pri = data.get("priority") or "Normal"
    if pri not in PRIORITIES:
        raise HTTPException(status_code=422, detail="Priority must be Normal or High.")
    i = ProjectInstruction(
        project_code=code, form_stage=_valid_stage(data.get("form_stage") or fs.ALL, pg=G.project_groups(db, code)),
        text=text, source=src,
        reference=(data.get("reference") or None), po_field=data.get("po_field"), chapters=_chapters(data.get("chapters")),
        priority=pri, version=1, status="Published" if publish else "Draft",
        flag="NEW" if publish else None, created_by=user, updated_by=user,
    )
    db.add(i)
    db.flush()
    return i


_CONTENT = ("form_stage", "text", "chapters", "priority")


def update_instruction(db: Session, i: ProjectInstruction, data: dict, user: str) -> ProjectInstruction:
    changed = False
    for k in ("form_stage", "text", "source", "reference", "chapters", "priority"):
        if k not in data or data[k] is None and k != "chapters":
            continue
        v = data[k]
        if k == "form_stage":
            v = _valid_stage(v, pg=G.project_groups(db, i.project_code))
        elif k == "chapters":
            v = _chapters(v)
        elif k == "text":
            v = (v or "").strip()
            if not v:
                raise HTTPException(status_code=422, detail="Type the instruction.")
        elif k == "source" and v not in SOURCES:
            raise HTTPException(status_code=422, detail="Source must be Client, PM or PO.")
        elif k == "priority" and v not in PRIORITIES:
            raise HTTPException(status_code=422, detail="Priority must be Normal or High.")
        if getattr(i, k) != v:
            setattr(i, k, v)
            changed = changed or k in _CONTENT
    if changed and i.status == "Published":
        i.version = (i.version or 1) + 1      # everyone it applies to acknowledges again
        i.flag = "CHANGED"
    i.updated_by = user
    db.flush()
    return i


def publish_drafts(db: Session, code: str, user: str) -> int:
    rows = [i for i in list_instructions(db, code) if i.status == "Draft"]
    already = any(i.status == "Published" for i in list_instructions(db, code))
    for i in rows:
        i.status = "Published"
        i.flag = "NEW" if already else None
        i.updated_by = user
    db.flush()
    return len(rows)


def _po_rules(db: Session) -> list:
    rows = db.query(PoInstructionRule).all()
    if rows:
        return rows
    from types import SimpleNamespace
    return [SimpleNamespace(template=t, field=f, form_stage=s) for t, f, s in po_rules.DEFAULT_RULES]


_PROJECT_FIELDS = ("copyediting_level", "trim_size", "color", "chapter_count", "manuscript_pages", "estimated_pages")


def draft_from_po(db: Session, project, user: Optional[str], template: Optional[str] = None, force: bool = False) -> int:
    """Draft instructions from the parsed PO in project.file_details. Skipped when PO drafts already exist."""
    code = project.project_code
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    template = template or fd.get("po_template")
    has_po = bool(fd.get("po_filename") or template)
    if not has_po:
        return 0
    existing = [i for i in list_instructions(db, code) if i.source == "PO"]
    if existing and not force:
        return 0
    if force:
        for i in existing:
            if i.status == "Draft":
                db.delete(i)
    fields = {k: getattr(project, k, None) for k in _PROJECT_FIELDS}
    rows = po_rules.draft_rows(fd, fields, template, _po_rules(db))
    pg = G.project_groups(db, code)
    n = 0
    for r in rows:
        # PO rules keep the old fixed names (shared by every client); each row lands in the project's groups
        keys, flagged = G.translate_legacy(r["form_stage"], pg)
        for k in keys:
            db.add(ProjectInstruction(project_code=code, form_stage=k, text=r["text"], source="PO",
                                      reference=f"PO · {r['po_field']}", po_field=r["po_field"], priority="Normal",
                                      version=1, status="Draft", flag=G.CHECK_FLAG if flagged else None,
                                      created_by=user, updated_by=user))
            n += 1
    db.flush()
    return n


def copy_instructions(db: Session, to_code: str, from_code: str, ids: Optional[Iterable[int]], user: str) -> int:
    src = list_instructions(db, from_code)
    if ids is not None:
        wanted = set(ids)
        src = [i for i in src if i.id in wanted]
    pg = G.project_groups(db, to_code)
    for i in src:
        # the other project's group may not exist here: translate (old names), else All stages flagged
        keys, flagged = ([i.form_stage], False) if (i.form_stage in pg.keys or i.form_stage == fs.ALL) \
            else G.translate_legacy(i.form_stage, pg)
        db.add(ProjectInstruction(project_code=to_code, form_stage=keys[0], flag=G.CHECK_FLAG if flagged else None,
                                  text=i.text, source=i.source,
                                  reference=f"Copied from {from_code}" + (f" · {i.reference}" if i.reference else ""),
                                  chapters=None, priority=i.priority, version=1, status="Draft",
                                  created_by=user, updated_by=user))
    db.flush()
    return len(src)


def relevant(db: Session, code: str, chapter: str, form_stage: Optional[str],
             pg: Optional["G.ProjectGroups"] = None) -> list[ProjectInstruction]:
    ch = norm_chapter(chapter)
    out = []
    pg = pg or G.project_groups(db, code)
    for i in list_instructions(db, code):
        if i.status != "Published":
            continue
        if i.form_stage != fs.ALL and not G.matches(i.form_stage, form_stage, pg):
            continue
        if i.chapters and ch not in [norm_chapter(c) for c in i.chapters]:
            continue
        out.append(i)
    return out


def _acked_keys(db: Session, code: str, chapter: str, username: str) -> set[tuple[int, int]]:
    # Read once, done: acknowledging an instruction version on one chapter covers every chapter of the project
    # (chapter-specific instructions only show on their chapters anyway).
    rows = db.query(InstructionAck.instruction_id, InstructionAck.version).filter(
        InstructionAck.project_code == code, InstructionAck.username == username).all()
    return {(a, v) for a, v in rows}


def pending_acks(db: Session, code: str, chapter: str, form_stage: Optional[str], username: Optional[str],
                 pg: Optional["G.ProjectGroups"] = None) -> list[ProjectInstruction]:
    # The PM writes and publishes the sheet: PM stages (Job Initiation, Finals…) have nothing to acknowledge.
    if not username or form_stage == fs.PM:
        return []
    done = _acked_keys(db, code, chapter, username)
    return [i for i in relevant(db, code, chapter, form_stage, pg) if (i.id, i.version) not in done]


def acknowledge(db: Session, code: str, chapter: str, stage_name: Optional[str], form_stage: Optional[str], username: str) -> int:
    rows = pending_acks(db, code, chapter, form_stage, username)
    for i in rows:
        db.add(InstructionAck(instruction_id=i.id, version=i.version, project_code=code, chapter=norm_chapter(chapter),
                              form_stage=form_stage, stage_name=stage_name, username=username))
    db.flush()
    return len(rows)


# ── query routes (From → To matrix) ─────────────────────────────────────────────────────────

ROUTE_TO = [s for s in fs.FORM_STAGES if s != "Manuscript Analysis"] + [fs.ANY]
ROUTE_FROM = [s for s in fs.FORM_STAGES if s != fs.PM]


def route_keys(pg: Optional["G.ProjectGroups"] = None) -> tuple[list[str], list[str]]:
    """(From rows, To columns) of the matrix: the old fixed list, or a project's / workflow's groups."""
    if pg is None or pg.legacy:
        return ROUTE_FROM, ROUTE_TO
    return [k for k in pg.keys if k != fs.PM], list(pg.keys) + [fs.ANY]


def route_matrix(db: Session, pg: Optional["G.ProjectGroups"] = None) -> dict[str, dict[str, bool]]:
    """Saved overrides are global (by group name), the default follows the groups (groups.default_route)."""
    saved = {(r.from_stage, r.to_stage): r.enabled for r in db.query(QueryRoute).all()}
    frm, to = route_keys(pg)
    dflt = (lambda f, t: G.default_route(pg, f, t)) if pg is not None and not pg.legacy else fs.default_route
    return {f: {t: saved.get((f, t), dflt(f, t)) for t in to if t != f} for f in frm}


def set_routes(db: Session, matrix: dict[str, dict[str, bool]], pg: Optional["G.ProjectGroups"] = None) -> None:
    frm, to = route_keys(pg)
    for f, row in (matrix or {}).items():
        if f not in frm:
            continue
        for t, on in (row or {}).items():
            if t not in to or t == f:
                continue
            r = db.get(QueryRoute, {"from_stage": f, "to_stage": t})
            if r is None:
                db.add(QueryRoute(from_stage=f, to_stage=t, enabled=bool(on)))
            else:
                r.enabled = bool(on)
    db.flush()


def allowed_targets(db: Session, from_stage: Optional[str], chapter: str, matrix: Optional[dict] = None,
                    pg: Optional["G.ProjectGroups"] = None) -> list[str]:
    """Stages this stage may send a query to for this chapter (matrix + the chapter's track)."""
    if pg is not None and not pg.legacy:
        frm, _ = route_keys(pg)
        if from_stage not in frm:
            return []
        row = (matrix if matrix is not None else route_matrix(db, pg)).get(from_stage, {})
        if row.get(fs.ANY):
            return [k for k in pg.keys if k != from_stage]
        return [k for k in pg.keys if k != from_stage and row.get(k)]
    if from_stage not in ROUTE_FROM:
        return []
    row = (matrix if matrix is not None else route_matrix(db)).get(from_stage, {})
    chain = fs.CHAINS[fs.chapter_track(chapter)]
    later = chain[chain.index(from_stage) + 1:] if from_stage in chain else [fs.PM]
    out = [t for t in later if row.get(t)]
    if row.get(fs.ANY):   # the "Stages" column: any other stage
        out += [s for s in fs.FORM_STAGES if s not in out and s != from_stage]
    return out


# ── queries ──────────────────────────────────────────────────────────────────────────────────

def list_queries(db: Session, code: str) -> list[ProjectQuery]:
    return db.query(ProjectQuery).filter(ProjectQuery.project_code == code).order_by(ProjectQuery.id).all()


def serialize_query(q: ProjectQuery, pg: Optional["G.ProjectGroups"] = None) -> dict:
    pg = _pg_of(q, pg)
    lab = (lambda v: pg.label(v)) if pg else (lambda v: v)
    return {
        "id": q.id, "project_code": q.project_code, "chapter": q.chapter, "label": fs.chapter_label(q.project_code, q.chapter),
        "query_no": q.query_no, "q_label": f"Q{q.query_no}", "from_stage": q.from_stage, "to_stage": q.to_stage,
        "from_label": lab(q.from_stage), "to_label": lab(q.to_stage),
        "location": q.location, "category": q.category, "text": q.text, "attachment_name": q.attachment_name,
        "has_attachment": bool(q.attachment_path), "status": q.status, "raised_by": q.raised_by,
        "raised_at": _iso(q.raised_at), "stage_response": q.stage_response, "responded_by": q.responded_by,
        "responded_at": _iso(q.responded_at), "escalated_from": q.escalated_from, "sent_by": q.sent_by,
        "sent_at": _iso(q.sent_at), "customer_response": q.customer_response, "resolved_by": q.resolved_by,
        "resolved_at": _iso(q.resolved_at), "instruction_id": q.instruction_id,
    }


def raise_query(db: Session, code: str, data: dict, user: str) -> ProjectQuery:
    chapter = norm_chapter(data.get("chapter"))
    if not chapter:
        raise HTTPException(status_code=422, detail="Pick the chapter.")
    pg = G.project_groups(db, code)
    frm = _valid_stage(data.get("from_stage"), allow_all=False, pg=pg)
    to = _valid_stage(data.get("to_stage"), allow_all=False, pg=pg)
    text = (data.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Type the query.")
    if to not in allowed_targets(db, frm, chapter, pg=pg):
        raise HTTPException(status_code=422, detail=f"{pg.label(frm)} can't send queries to {pg.label(to)} "
                                                    f"(see the From → To matrix).")
    cat = data.get("category") or None
    if cat and cat not in CATEGORIES:
        raise HTTPException(status_code=422, detail="Unknown category.")
    n = (db.query(ProjectQuery).filter(ProjectQuery.project_code == code, ProjectQuery.chapter == chapter).count()) + 1
    q = ProjectQuery(project_code=code, chapter=chapter, query_no=n, from_stage=frm, to_stage=to,
                     location=(data.get("location") or None), category=cat, text=text,
                     status="WithPM" if to == fs.PM else "Open", raised_by=user)
    db.add(q)
    db.flush()
    return q


def respond(db: Session, q: ProjectQuery, text: str, user: str) -> ProjectQuery:
    if q.status != "Open":
        raise HTTPException(status_code=409, detail="This query is no longer open.")
    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Type a response.")
    q.status, q.stage_response, q.responded_by, q.responded_at = "Answered", text, user, _now()
    db.flush()
    return q


def escalate(db: Session, q: ProjectQuery, note: Optional[str], user: str) -> ProjectQuery:
    if q.status != "Open":
        raise HTTPException(status_code=409, detail="This query is no longer open.")
    q.status, q.escalated_from, q.responded_by, q.responded_at = "WithPM", q.to_stage, user, _now()
    note = (note or "").strip()
    if note:
        q.stage_response = f"Note to PM: {note}"
    db.flush()
    return q


def resolve(db: Session, q: ProjectQuery, answer: str, user: str) -> ProjectQuery:
    if q.status not in ("WithPM", "Sent"):
        raise HTTPException(status_code=409, detail="Only queries with the PM or sent to the customer can be resolved.")
    answer = (answer or "").strip()
    if not answer:
        raise HTTPException(status_code=422, detail="Type the customer's answer.")
    q.status, q.customer_response, q.resolved_by, q.resolved_at = "Resolved", answer, user, _now()
    db.flush()
    return q


def add_answer_to_instructions(db: Session, q: ProjectQuery, form_stage: str, user: str) -> ProjectInstruction:
    if q.status != "Resolved" or not q.customer_response:
        raise HTTPException(status_code=409, detail="Only a resolved query's answer can be added.")
    if q.instruction_id:
        raise HTTPException(status_code=409, detail="Already added to the instruction sheet.")
    i = create_instruction(db, q.project_code, {
        "form_stage": form_stage, "text": q.customer_response, "source": "Client",
        "reference": f"Customer answer to {fs.chapter_label(q.project_code, q.chapter)} Q{q.query_no}",
    }, user, publish=True)
    q.instruction_id = i.id
    db.flush()
    return i


def chapter_no(chapter: Optional[str]) -> Optional[str]:
    """"00" / "Book 00 - Art" / "Ch 1 - Art" / "01" → "00" / "00" / "01" / "01"; "Design" → None."""
    m = re.search(r"\d+", chapter or "")
    return m.group().zfill(2) if m else None


def receives(q_chapter: str, recv_chapter: str, art_nos: set) -> bool:
    """Does the chapter record ``recv_chapter`` handle a query saved on ``q_chapter``?

    Art and Design work on their own chapter records ("Ch 01 - Art", "Book 00 - Art", "Design"), so a query raised
    on manuscript chapter 01 to Art lands on "Ch 01 - Art" (or, if there is none, the book-level art chapter
    "Book 00 - Art", linked to the whole book); a query to Design lands on the book's "Design" chapter; and a query
    raised on an art chapter to a manuscript stage lands on the manuscript chapter with the same number.
    ``art_nos``: chapter numbers that have their own art chapter in the project."""
    q, r = norm_chapter(q_chapter), norm_chapter(recv_chapter)
    if q == r:
        return True
    track = fs.chapter_track(r)
    qn, rn = chapter_no(q), chapter_no(r)
    if track == "design":
        return fs.chapter_track(q) != "design"
    if track == "art":
        if fs.chapter_track(q) == "art":
            return False
        if qn is not None and qn == rn:
            return True
        return rn == "00" and qn is not None and qn not in art_nos      # book-level art chapter covers the rest
    # manuscript chapter: queries raised on its art chapter
    return fs.chapter_track(q) == "art" and qn is not None and qn == rn


def _art_nos(db: Session, code: str) -> set:
    from app.domains.workflow.models import ChapterInfo
    rows = db.query(ChapterInfo.chapters).filter(ChapterInfo.project == code).all()
    return {chapter_no(c) for (c,) in rows if fs.chapter_track(c) == "art" and chapter_no(c) is not None}


def incoming_for(db: Session, code: str, chapter: str, form_stage: Optional[str],
                 pg: Optional["G.ProjectGroups"] = None) -> list[ProjectQuery]:
    """Queries this chapter record must handle at its form stage (its own + those routed to it, see receives)."""
    if not form_stage:
        return []
    pg = pg or G.project_groups(db, code)
    qs = db.query(ProjectQuery).filter(ProjectQuery.project_code == code).order_by(ProjectQuery.id).all()
    nos = _art_nos(db, code)
    return [q for q in qs if G.matches(q.to_stage, form_stage, pg) and receives(q.chapter, chapter, nos)]


def open_for_stage(db: Session, code: str, chapter: str, form_stage: Optional[str],
                   pg: Optional["G.ProjectGroups"] = None) -> list[ProjectQuery]:
    return [q for q in incoming_for(db, code, chapter, form_stage, pg) if q.status == "Open"]


def chapter_workflow(db: Session, code: str, chapter: str) -> Optional[str]:
    from app.domains.workflow.models import ChapterInfo
    ch = norm_chapter(chapter)
    for r in db.query(ChapterInfo).filter(ChapterInfo.project == code).all():
        if norm_chapter(r.chapters) == ch:
            return r.workflow
    return None


def stage_form(db: Session, code: str, chapter: Optional[str], stage_name: Optional[str],
               pg: Optional["G.ProjectGroups"] = None, workflow: Optional[str] = None) -> Optional[str]:
    """The form row (project group / PM / Index) of a chapter's stage."""
    pg = pg or G.project_groups(db, code)
    if workflow is None and chapter and not pg.legacy:
        workflow = chapter_workflow(db, code, chapter)
    return G.group_of_stage(db, pg, stage_name, workflow)


def form_chapters(db: Session, code: str, pg: Optional["G.ProjectGroups"] = None) -> list[dict]:
    """The project's chapters (as uploaded / mapped) for the Query Form's chapter picker: label, current stage,
    its form stage, and for each From stage the To stages the matrix allows for that chapter."""
    from app.domains.workflow.models import ChapterInfo
    pg = pg or G.project_groups(db, code)
    rows = db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
    matrix = route_matrix(db, pg)
    frm, _ = route_keys(pg)
    seen, out = set(), []
    for r in rows:
        ch = norm_chapter(r.chapters)
        if not ch or ch in seen:
            continue
        seen.add(ch)
        form = G.group_of_stage(db, pg, r.stage_name, r.workflow)
        out.append({"chapter": ch, "title": r.chapter_title, "label": fs.chapter_label(code, ch),
                    "track": fs.chapter_track(ch), "stage_name": r.stage_name, "workflow": r.workflow,
                    "form_stage": form, "form_stage_label": pg.label(form),
                    "allowed_to": {f: allowed_targets(db, f, ch, matrix, pg) for f in frm}})
    key = lambda c: (0 if c["chapter"][:2].isdigit() else 1, c["chapter"])
    return sorted(out, key=key)


# ── work gate ────────────────────────────────────────────────────────────────────────────────

def gate(db: Session, code: str, chapter: str, stage_name: str, username: Optional[str]) -> dict:
    pg = G.project_groups(db, code)
    form = stage_form(db, code, chapter, stage_name, pg)
    acks = pending_acks(db, code, chapter, form, username, pg)
    openq = open_for_stage(db, code, chapter, form, pg)
    return {"form_stage": form, "form_stage_label": pg.label(form), "pending_acks": len(acks),
            "open_queries": len(openq), "blocked": bool(acks or openq)}


def enforce_gate(db: Session, code: Optional[str], chapter: Optional[str], stage_name: Optional[str],
                 username: Optional[str], *, check_ack: bool = True) -> None:
    """409 while instructions wait for the assignee's acknowledgement or queries to this stage are Open."""
    if not (code and chapter and stage_name):
        return
    g = gate(db, code, chapter, stage_name, username if check_ack else None)
    reasons = []
    if check_ack and g["pending_acks"]:
        reasons.append(f"acknowledge {g['pending_acks']} project instruction(s)")
    if g["open_queries"]:
        reasons.append(f"answer or raise to the PM {g['open_queries']} open quer{'y' if g['open_queries'] == 1 else 'ies'}")
    if reasons:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"{fs.chapter_label(code, chapter)} · {stage_name}: first " + " and ".join(reasons)
                                   + " (Instructions & queries).")


# ── Excel + customer email ───────────────────────────────────────────────────────────────────

def _xlsx(title: str, header: list[str], rows: list[list]) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(header)
    for c in ws[2]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="F1EEE6")
    for r in rows:
        ws.append(["" if v is None else v for v in r])
    for col in ws.columns:
        letter = col[0].column_letter
        width = max(len(str(c.value or "")) for c in col[1:]) if len(col) > 1 else 10
        ws.column_dimensions[letter].width = min(max(10, width + 2), 70)
        for c in col[2:]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A3"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def instructions_xlsx(db: Session, code: str) -> bytes:
    acks = ack_map(db, code)
    pg = G.project_groups(db, code)
    rows = sorted(list_instructions(db, code), key=lambda i: (pg.order(i.form_stage), i.id))
    return _xlsx(f"Project Instruction Sheet – {code}",
                 ["To stage", "Instruction", "Source", "Reference", "Applies to", "Priority", "Added by", "Version",
                  "Status", "Acknowledged by"],
                 [[pg.label(i.form_stage), i.text, i.source, i.reference, ", ".join(i.chapters) if i.chapters else "All",
                   i.priority, i.created_by, f"v{i.version}", i.status,
                   ", ".join(sorted({a["username"] for a in acks.get(i.id, [])}))] for i in rows])


def queries_xlsx(db: Session, code: str, ids: Optional[set[int]] = None) -> bytes:
    rows = [q for q in list_queries(db, code) if ids is None or q.id in ids]
    pg = G.project_groups(db, code)
    return _xlsx(f"Query Form – {code}",
                 ["Chapter", "Q#", "From stage", "To stage", "Location", "Category", "Query", "Raised by", "Date",
                  "Status", "Stage response", "Responded by", "Customer response", "Resolved by"],
                 [[fs.chapter_label(code, q.chapter), f"Q{q.query_no}", pg.label(q.from_stage), pg.label(q.to_stage),
                   q.location,
                   q.category, q.text, q.raised_by, q.raised_at.date().isoformat() if q.raised_at else None,
                   q.status, q.stage_response, q.responded_by, q.customer_response, q.resolved_by] for q in rows])


def send_to_customer(db: Session, project, ids: list[int], to_email: Optional[str], cc: Optional[list[str]],
                     user: str, pm_email: Optional[str] = None) -> int:
    code = project.project_code
    qs = [q for q in list_queries(db, code) if q.id in set(ids)]
    if not qs:
        raise HTTPException(status_code=422, detail="Select the queries to send.")
    bad = [f"{fs.chapter_label(code, q.chapter)} Q{q.query_no}" for q in qs if q.status != "WithPM"]
    if bad:
        raise HTTPException(status_code=409, detail="Only queries with the PM can be sent: " + ", ".join(bad))
    to_email = (to_email or project.customer_contact or "").strip()
    if not to_email or "@" not in to_email:
        raise HTTPException(status_code=422, detail="Add the customer's email (Customer contact in the project information).")
    title = project.project_title or code
    lines = [f"{fs.chapter_label(code, q.chapter)} Q{q.query_no} ({q.location or '—'}): {q.text}" for q in qs]
    text = (f"Dear Customer,\n\nPlease answer the following {len(qs)} quer{'y' if len(qs) == 1 else 'ies'} for "
            f"{title} ({code}).\n\n" + "\n".join(lines) + "\n\nThe same list is attached as an Excel file.\n\nRegards,\n"
            + user)
    trs = "".join(f"<tr><td>{escape(fs.chapter_label(code, q.chapter))}</td><td>Q{q.query_no}</td>"
                  f"<td>{escape(q.location or '')}</td><td>{escape(q.text)}</td></tr>" for q in qs)
    html = (f"<p>Dear Customer,</p><p>Please answer the following {len(qs)} quer{'y' if len(qs) == 1 else 'ies'} for "
            f"<b>{escape(title)}</b> ({escape(code)}).</p><table border='1' cellpadding='6' cellspacing='0' "
            f"style='border-collapse:collapse;font-family:Arial;font-size:13px'><tr style='background:#f1eee6'>"
            f"<th>Chapter</th><th>Q#</th><th>Location</th><th>Query</th></tr>{trs}</table>"
            f"<p>The same list is attached as an Excel file.</p><p>Regards,<br>{escape(user)}</p>")
    from app.domains.notifications.email_service import send_email
    cc_list = [c for c in (cc or []) if c and "@" in c]
    if pm_email and pm_email not in cc_list:
        cc_list.append(pm_email)
    ok = send_email(to_email, f"Queries – {title} ({code})", text, html_body=html, cc_emails=cc_list or None,
                    attachments=[{"content": queries_xlsx(db, code, {q.id for q in qs}), "filename": f"{code}_queries.xlsx",
                                  "maintype": "application",
                                  "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet"}])
    if not ok:
        raise HTTPException(status_code=502, detail="The email could not be sent. Nothing was changed; try again.")
    now = _now()
    for q in qs:
        q.status, q.sent_by, q.sent_at = "Sent", user, now
    db.flush()
    return len(qs)

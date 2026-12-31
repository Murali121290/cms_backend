"""Book estimation API (/api/v2/estimations).

Who may do what:
    Estimation Manager / Admin  – everything on the Estimation side; may send straight to the PM (no self-approval).
    Estimation Operator         – create / edit drafts and submit them; a Manager approves before they go to the PM.
    The project's PM            – gets the estimate PDF by mail when it is sent, and can view / download it in Inkflow.
                                  No approval step: "Sent to PM" is final. Changes go through the Manager's Revise (R1, R2…).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.models import User
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.estimation.mail import build_pm_mail, send_pm_mail
from app.domains.estimation.pdf import billing_notes_pdf, estimate_pdf, invoice_pdf
from app.domains.estimation.models import (Estimation, EstimationBillingNote, EstimationHistory, EstimationInvoice,
                                          EstimationInvoiceItem, EstimationItem, EstimationSetting)
from app.domains.projects.models import Project
from app.services.project_intake import _is_admin, _roles

router = APIRouter(prefix="/estimations", tags=["Book Estimation"])


def get_current_user(user=Depends(get_current_user_from_cookie)):
    """The logged-in user (session cookie); no session → 401. Every estimation endpoint needs a login."""
    if user is None:
        raise HTTPException(401, "Not authenticated")
    return user

SETTING_KEYS = ("categories", "types", "currencies", "company_estimation", "company_invoice", "email", "billing_locations")


def settings(db: Session) -> dict:
    """All estimation settings from the DB (seeded by migration 0103, edited on the Settings screen)."""
    return {r.key: r.value for r in db.query(EstimationSetting).all()}


def _cats(db: Session) -> list:
    return [c["name"] for c in settings(db).get("categories", []) if c.get("name")]


def _types(db: Session) -> list:
    return list(settings(db).get("types", []))


def _curs(db: Session) -> list:
    return list(settings(db).get("currencies", []))
STATUS_LABEL = {"draft": "Draft", "submitted": "Submitted", "approved": "Approved", "sent_to_pm": "Sent to PM",
                "accepted": "Sent to PM", "returned": "Returned"}


# ── access ────────────────────────────────────────────────────────────────────────────────────────────────────
def is_team(user) -> bool:
    return _is_admin(user) or bool(_roles(user) & {"estimation manager", "estimation operator"})


def is_manager(user) -> bool:
    return _is_admin(user) or "estimation manager" in _roles(user)


def is_pm_of(user, project: Project) -> bool:
    u = getattr(user, "username", None)
    return bool(u) and u in (project.project_manager, project.hybrid_project_manager)


def _now():
    return datetime.now(timezone.utc)


def make_estimation_no(db: Session, project: Project) -> str:
    """The last number in the project code + "E" (Seguin_190425 → 190425E); P<id>E when the code has no number."""
    m = re.search(r"(\d+)(?!.*\d)", project.project_code or "")
    no = f"{m.group(1)}E" if m else f"P{project.id}E"
    clash = db.query(Estimation).filter(Estimation.estimation_no == no, Estimation.project_id != project.id).first()
    return f"{no}-{project.id}" if clash else no


def _display_no(e: Estimation) -> str:
    return e.estimation_no + (f"-R{e.revision}" if e.revision else "")


def _user_names(db: Session, usernames) -> dict:
    names = {u for u in usernames if u}
    if not names:
        return {}
    rows = db.query(User).filter(User.username.in_(names)).all()
    return {u.username: (" ".join(x for x in (u.first_name, u.last_name) if x).strip() or u.username) for u in rows}


def _attention(p: Project) -> str:
    """Attn on the PDFs: the client contact's name (first name + surname). Never an email – blank when no name is known."""
    c = p.client
    name = " ".join(x for x in ((getattr(c, "first_name", None) or "").strip(), (getattr(c, "surname", None) or "").strip()) if x) if c else ""
    if name:
        return name
    contact = (p.customer_contact or "").strip()
    return "" if "@" in contact else contact


def _project_out(db: Session, p: Project) -> dict:
    names = _user_names(db, [p.project_manager])
    return {
        "id": p.id, "code": p.project_code, "title": p.project_title or p.project_code, "author": p.author_name,
        "isbn": p.isbn_no or p.eisbn_no, "client": p.client_name, "pm": p.project_manager,
        "pm_name": names.get(p.project_manager, p.project_manager),
        "due_date": p.due_date.isoformat() if p.due_date else None,
        # estimate uses the estimated page count; invoices use the actual page count
        "pages": p.estimated_pages or 0, "actual_pages": p.actual_pages or 0, "chapters": p.chapter_count or 0,
        "status": p.status, "billing_location": p.billing_location, "copyediting_level": p.copyediting_level,
        "composition": p.composition, "color": p.color, "alt_text": p.alt_text,
        "accessibility": p.accessibility, "xml_standard": p.xml_standard, "manuscript_pages": p.manuscript_pages,
        "project_type": p.project_type, "category": p.category, "priority": p.priority,
        # for the printed estimate / invoice
        "customer_no": ((getattr(p.client, "division", None) or "").strip() if p.client else "") or p.division_code,  # client's current code first "attention": _attention(p),
        "copyright": p.copyright_year, "edition": p.edition,
        "po": ((p.file_details or {}).get("po_number") or (p.file_details or {}).get("customer_po")) if isinstance(p.file_details, dict) else None,
        "vendor_no": getattr(p.client, "vendor_number", None) if p.client else None,
        "bill_to": [x for x in (
            (getattr(p.client, "name_company", None) or p.client_name) if p.client else p.client_name,
            getattr(p.client, "address1", None) if p.client else None,
            getattr(p.client, "address2", None) if p.client else None,
            " ".join(x for x in ((getattr(p.client, "city", None) or "") + ("," if getattr(p.client, "city", None) else ""),
                                 getattr(p.client, "state", None) or "", getattr(p.client, "zip_code", None) or "") if x).strip(", ") if p.client else None,
            getattr(p.client, "country", None) if p.client else None,
        ) if x],
    }


def _est_out(db: Session, e: Optional[Estimation]) -> Optional[dict]:
    if not e:
        return None
    names = _user_names(db, [e.created_by, e.approved_by, e.sent_by, e.pm_username] + [h.username for h in e.history])
    return {
        "id": e.id, "estimation_no": _display_no(e), "revision": e.revision, "currency": e.currency,
        "display_date": e.display_date, "status": e.status, "status_label": STATUS_LABEL.get(e.status, e.status),
        "via_operator": e.via_operator, "total": float(e.total or 0),
        "created_by": names.get(e.created_by, e.created_by), "approved_by": names.get(e.approved_by, e.approved_by),
        "sent_by": names.get(e.sent_by, e.sent_by), "sent_at": e.sent_at.isoformat() if e.sent_at else None,
        "pm_name": names.get(e.pm_username, e.pm_username), "pm_response": e.pm_response, "pm_comment": e.pm_comment,
        "pm_responded_at": e.pm_responded_at.isoformat() if e.pm_responded_at else None,
        "items": [{
            "id": i.id, "line_item_no": i.line_item_no, "category": i.category, "item": i.item, "type": i.type,
            "price": float(i.price or 0), "unit": i.unit, "quantity": float(i.quantity or 0),
            "total": float((i.price or 0) * (i.quantity or 0)), "note": i.note, "added_by_pm": i.added_by_pm,
        } for i in e.items],
        "history": [{"at": h.at.isoformat() if h.at else None, "user": names.get(h.username, h.username),
                     "action": h.action, "detail": h.detail} for h in e.history[:100]],
    }


def _can(user, p: Project, e: Optional[Estimation]) -> dict:
    team, mgr, pm = is_team(user), is_manager(user), is_pm_of(user, p)
    st = e.status if e else "draft"
    editable = team and st in ("draft", "returned") and (mgr or not e or e.created_by in (None, user.username))
    return {
        "team": team, "manager": mgr, "pm": pm,
        "edit": editable,
        "submit": editable and not mgr,
        "send": mgr and st in ("draft", "returned", "approved"),
        "approve": mgr and st == "submitted",
        "return_to_operator": mgr and st == "submitted",
        "reopen": mgr and st == "approved",
        "revise": mgr and st == "sent_to_pm",       # back to draft; the next send is revision R+1 and mails a new PDF
    }


def _log(db: Session, e: Estimation, user, action: str, detail: str = "") -> None:
    db.add(EstimationHistory(estimation_id=e.id, username=getattr(user, "username", None), action=action, detail=detail))


def _recalc(e: Estimation) -> None:
    e.total = sum((Decimal(str(i.price or 0)) * Decimal(str(i.quantity or 0)) for i in e.items), Decimal("0"))


def _get_project(db: Session, project_id: int) -> Project:
    p = db.query(Project).filter(Project.id == project_id, Project.is_deleted.is_(False)).first()
    if not p:
        raise HTTPException(404, "Project not found")
    return p


# ── schemas ───────────────────────────────────────────────────────────────────────────────────────────────────
class ItemIn(BaseModel):
    line_item_no: Optional[str] = None
    category: str
    item: str = ""
    type: Optional[str] = None
    price: float = 0
    unit: Optional[str] = None
    quantity: float = 0
    note: Optional[str] = None
    added_by_pm: bool = False


class SaveIn(BaseModel):
    currency: str = "USD"
    display_date: Optional[str] = None
    items: List[ItemIn] = Field(default_factory=list)


class ExtraIn(BaseModel):
    category: str = "Miscellaneous"
    item: str
    unit: Optional[str] = None
    quantity: float = 1
    note: Optional[str] = None


class ActionIn(BaseModel):
    action: str                      # submit | approve | return | reopen | send | revise
    comment: Optional[str] = None
    no_mail: bool = False             # send: mark Sent to PM without emailing the PDF
    extras: List[ExtraIn] = Field(default_factory=list)


# ── endpoints ─────────────────────────────────────────────────────────────────────────────────────────────────
@router.get("/meta")
def meta(db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    return {**settings(db), "team": is_team(user), "manager": is_manager(user)}


@router.put("/settings/{key}")
def update_setting(key: str, value: Any = Body(...), db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    if not is_manager(user):
        raise HTTPException(403, "Only the Estimation Manager or an Admin can change estimation settings.")
    if key not in SETTING_KEYS:
        raise HTTPException(404, "Unknown setting")
    if key in ("types", "currencies") and not (isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)):
        raise HTTPException(400, "Give a list of names.")
    if key == "categories" and not (isinstance(value, list) and value and all(isinstance(x, dict) and str(x.get("name", "")).strip() for x in value)):
        raise HTTPException(400, "Each category needs a name.")
    if (key.startswith("company_") or key in ("email", "billing_locations")) and not isinstance(value, dict):
        raise HTTPException(400, "Company details must be an object.")
    row = db.query(EstimationSetting).filter(EstimationSetting.key == key).first() or EstimationSetting(key=key)
    row.value, row.updated_by = value, user.username
    db.add(row); db.commit()
    return settings(db)


@router.get("/books")
def books(db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    """Every live project for the Estimation team, with its estimate status."""
    if not is_team(user):
        raise HTTPException(403, "Only the Estimation team can see this list.")
    projects = db.query(Project).filter(Project.is_deleted.is_(False), Project.project_code.isnot(None)) \
        .order_by(Project.id.desc()).all()
    ests = {e.project_id: e for e in db.query(Estimation).all()}
    names = _user_names(db, [p.project_manager for p in projects])
    out = []
    for p in projects:
        e = ests.get(p.id)
        out.append({
            "id": p.id, "code": p.project_code, "title": p.project_title or p.project_code, "client": p.client_name,
            "pm_name": names.get(p.project_manager, p.project_manager),
            "pages": p.estimated_pages or 0,
            "estimation_no": _display_no(e) if e else make_estimation_no(db, p),
            "status": e.status if e else None, "status_label": STATUS_LABEL.get(e.status) if e else "Not estimated",
            "pm_response": e.pm_response if e else None, "total": float(e.total) if e else None,
            "currency": e.currency if e else None,
        })
    return out


@router.get("/project/{project_id}")
def get_for_project(project_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p = _get_project(db, project_id)
    e = db.query(Estimation).filter(Estimation.project_id == p.id).first()
    team, pm = is_team(user), is_pm_of(user, p)
    if not team:
        # The PM sees it only once it was sent to them (and afterwards); nobody else outside the team sees it.
        if not (pm and e and e.sent_at):
            raise HTTPException(403 if not pm else 404, "No estimate has been sent for this project yet.")
    return {"project": _project_out(db, p), "estimation": _est_out(db, e),
            "suggested_no": make_estimation_no(db, p) if not e else None, "can": _can(user, p, e)}


@router.put("/project/{project_id}")
def save(project_id: int, body: SaveIn, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p = _get_project(db, project_id)
    e = db.query(Estimation).filter(Estimation.project_id == p.id).first()
    if not _can(user, p, e)["edit"]:
        raise HTTPException(403, "You can't edit this estimate now.")
    if body.currency not in _curs(db):
        raise HTTPException(400, "Unknown currency")
    if not e:
        e = Estimation(project_id=p.id, estimation_no=make_estimation_no(db, p), created_by=user.username,
                       via_operator=not is_manager(user))
        db.add(e)
        db.flush()
        _log(db, e, user, "created", f"Estimate {e.estimation_no} created")
    e.currency, e.display_date = body.currency, body.display_date
    e.items.clear()
    db.flush()
    cats, types = _cats(db), _types(db)
    for n, it in enumerate(body.items):
        if it.category not in cats:
            raise HTTPException(400, f"Unknown category: {it.category}")
        e.items.append(EstimationItem(
            sort_order=n, line_item_no=it.line_item_no, category=it.category, item=it.item.strip(),
            type=it.type if it.type in types else None, price=Decimal(str(max(0, it.price))), unit=it.unit,
            quantity=Decimal(str(max(0, it.quantity))), note=it.note, added_by_pm=it.added_by_pm and e.status == "returned"))
    _recalc(e)
    _log(db, e, user, "saved", f"{len(body.items)} line(s), total {e.currency} {e.total:.2f}")
    db.commit()
    db.refresh(e)
    return {"project": _project_out(db, p), "estimation": _est_out(db, e), "can": _can(user, p, e)}


def _queue_pm_mail(db: Session, background: BackgroundTasks, e: Estimation, out: dict, user) -> None:
    """Email the PM that an estimate is waiting (or, while `test_to` is set, the test address)."""
    cfg = settings(db).get("email") or {}
    if not cfg.get("enabled", True):
        return
    pm = db.query(User).filter(User.username == e.pm_username).first()
    pm_email = getattr(pm, "email", None)
    to = (cfg.get("test_to") or "").strip() or pm_email
    if not to:
        _log(db, e, user, "mail_failed", "The PM has no email address in Inkflow")
        db.commit()
        return
    names = _user_names(db, [user.username])
    subject, text, body = build_pm_mail(
        pm_name=out["project"].get("pm_name") or e.pm_username, project=out["project"], est=out["estimation"],
        sender_name=names.get(user.username, user.username), app_url=cfg.get("app_url") or "http://10.1.6.72:8085",
        intended_for=f"{pm_email or 'the PM'}" if cfg.get("test_to") else None)
    pdf = {"project": out["project"], "est": out["estimation"], "company": _company(settings(db), "estimation", out["project"].get("billing_location")),
           "app_url": cfg.get("app_url") or "http://10.1.6.72:8085"}
    background.add_task(send_pm_mail, e.id, to, subject, text, body, user.username, pdf)


@router.post("/project/{project_id}/action")
def action(project_id: int, body: ActionIn, background: BackgroundTasks,
           db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p = _get_project(db, project_id)
    e = db.query(Estimation).filter(Estimation.project_id == p.id).first()
    if not e:
        raise HTTPException(400, "Save the estimate first.")
    can, a, comment = _can(user, p, e), body.action, (body.comment or "").strip()

    if a == "submit":
        if not can["submit"]:
            raise HTTPException(403, "You can't submit this estimate.")
        e.status, e.via_operator = "submitted", True
        _log(db, e, user, "submitted", "Sent to the Estimation Manager for approval")
    elif a == "approve":
        if not can["approve"]:
            raise HTTPException(403, "Only the Estimation Manager can approve.")
        e.status, e.approved_by = "approved", user.username
        _log(db, e, user, "approved")
    elif a == "return":
        if not can["return_to_operator"]:
            raise HTTPException(403, "Only the Estimation Manager can return it.")
        e.status = "returned"
        e.pm_response = None
        _log(db, e, user, "returned_to_operator", comment)
    elif a == "reopen":
        if not can["reopen"]:
            raise HTTPException(403, "Only the Estimation Manager can reopen it.")
        e.status = "draft"
        _log(db, e, user, "reopened")
    elif a == "send":
        if not can["send"]:
            raise HTTPException(403, "Only the Estimation Manager can send to the PM.")
        if e.status == "submitted":
            raise HTTPException(400, "Approve it first.")
        if not p.project_manager:
            raise HTTPException(400, "This project has no PM. Set the PM on the project first.")
        if not e.items:
            raise HTTPException(400, "Add at least one line item.")
        if not (p.estimated_pages or 0) > 0:
            raise HTTPException(400, "Estimated pages is 0 for this project. Update the estimated page count first.")
        if e.sent_at:                                   # sending again after a Revise → next revision
            e.revision += 1
        for i in e.items:
            i.added_by_pm = False
        e.status, e.sent_by, e.sent_at, e.pm_username = "sent_to_pm", user.username, _now(), p.project_manager
        e.pm_response, e.pm_comment, e.pm_responded_at = None, None, None
        _recalc(e)
        _log(db, e, user, "sent_to_pm", f"{_display_no(e)} sent to {p.project_manager} ({e.currency} {e.total:.2f})"
             + (" – without mail" if body.no_mail else ""))
    elif a == "revise":
        if not can["revise"]:
            raise HTTPException(403, "Only the Estimation Manager can revise a sent estimate.")
        e.status = "draft"
        _log(db, e, user, "revised", comment or f"Reopened {_display_no(e)} for changes; the next send is a new revision")
    else:
        raise HTTPException(400, "Unknown action")

    db.commit()
    db.refresh(e)
    out = {"project": _project_out(db, p), "estimation": _est_out(db, e), "can": _can(user, p, e)}
    if a == "send" and not body.no_mail:
        _queue_pm_mail(db, background, e, out, user)
    return out



# ── billing notes · actual quantities · invoices ───────────────────────────────────────────────────────────────
def _billing_estimation(db: Session, project_id: int, user, invoice: bool = False) -> tuple:
    """Billing notes open once the estimate is saved; invoices once it was sent to the PM."""
    p = _get_project(db, project_id)
    if not is_team(user):
        raise HTTPException(403, "Only the Estimation team handles billing and invoices.")
    e = db.query(Estimation).filter(Estimation.project_id == p.id).first()
    if not e:
        raise HTTPException(400, "Save the estimate first.")
    if invoice and e.status not in ("sent_to_pm", "accepted"):
        raise HTTPException(400, "Invoices open once the estimate has been sent to the PM.")
    return p, e


def _billing_out(db: Session, p: Project, e: Estimation, user) -> dict:
    names = _user_names(db, [n.username for n in e.notes] + [i.created_by for i in e.invoices])
    est_total = float(e.total or 0)
    invoiced = float(sum((i.total or 0) for i in e.invoices))
    per_page = {c["name"] for c in settings(db).get("categories", []) if c.get("per_page")}
    return {
        "project": _project_out(db, p), "estimation_no": _display_no(e), "currency": e.currency,
        "est_total": est_total, "invoiced_total": invoiced, "remaining": max(0.0, est_total - invoiced),
        "invoice_status": "Not invoiced" if not e.invoices else ("Fully Invoiced" if invoiced >= est_total - 0.005 else "Partially Invoiced"),
        "can_invoice": is_manager(user), "actual_pages": p.actual_pages or 0, "ms_pages": p.manuscript_pages or 0,
        "notes": [{"id": n.id, "user": names.get(n.username, n.username), "username": n.username,
                   "date": n.created_at.date().isoformat() if n.created_at else None, "note": n.note,
                   "chargeable": n.chargeable} for n in e.notes],
        "lines": [{"id": i.id, "category": i.category, "item": i.item, "type": i.type, "price": float(i.price or 0),
                   "unit": i.unit, "quantity": float(i.quantity or 0), "note": i.note,
                   "actual_quantity": float(i.actual_quantity) if i.actual_quantity is not None else None,
                   "per_page": i.category in per_page} for i in e.items],
        "invoices": [{
            "id": v.id, "invoice_no": v.invoice_no, "invoice_date": v.invoice_date, "currency": v.currency,
            "total": float(v.total or 0), "kind": v.kind, "terms": v.terms, "created_by": names.get(v.created_by, v.created_by),
            "items": [{"category": x.category, "item": x.item, "type": x.type, "price": float(x.price or 0), "unit": x.unit,
                       "quantity": float(x.quantity or 0), "total": float((x.price or 0) * (x.quantity or 0)),
                       "est_total": float(x.est_total) if x.est_total is not None else None, "note": x.note,
                       "line_item_no": x.line_item_no} for x in v.items],
        } for v in e.invoices],
    }


class NoteIn(BaseModel):
    note: str
    chargeable: bool


class NotesUpdateIn(BaseModel):
    notes: List[dict] = Field(default_factory=list)   # [{id, note, chargeable}]


class ActualsIn(BaseModel):
    lines: List[dict] = Field(default_factory=list)   # [{id, actual_quantity}]


class InvoiceItemIn(BaseModel):
    line_item_no: Optional[str] = None
    category: str
    item: str = ""
    type: Optional[str] = None
    price: float = 0
    unit: Optional[str] = None
    quantity: float = 0
    est_total: Optional[float] = None
    note: Optional[str] = None


class InvoiceIn(BaseModel):
    invoice_date: str
    currency: str
    terms: Optional[str] = None
    items: List[InvoiceItemIn]


@router.get("/project/{project_id}/billing")
def billing(project_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user)
    return _billing_out(db, p, e, user)


@router.post("/project/{project_id}/notes")
def add_note(project_id: int, body: NoteIn, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user)
    if not body.note.strip():
        raise HTTPException(400, "Billing notes are required.")
    e.notes.append(EstimationBillingNote(username=user.username, note=body.note.strip(), chargeable=body.chargeable))
    _log(db, e, user, "billing_note", ("Chargeable: " if body.chargeable else "Non chargeable: ") + body.note.strip()[:200])
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


@router.put("/project/{project_id}/notes")
def update_notes(project_id: int, body: NotesUpdateIn, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user)
    by_id = {n.id: n for n in e.notes}
    for x in body.notes:
        n = by_id.get(int(x.get("id", 0)))
        if not n:
            continue
        if n.username != user.username and not is_manager(user):
            raise HTTPException(403, "You can only change your own notes.")
        if str(x.get("note", "")).strip():
            n.note = str(x["note"]).strip()
        n.chargeable = bool(x.get("chargeable", n.chargeable))
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


@router.delete("/project/{project_id}/notes")
def delete_notes(project_id: int, ids: str, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user)
    want = {int(i) for i in ids.split(",") if i.strip().isdigit()}
    for n in [n for n in e.notes if n.id in want]:
        if n.username != user.username and not is_manager(user):
            raise HTTPException(403, "You can only delete your own notes.")
        e.notes.remove(n)
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


@router.put("/project/{project_id}/actuals")
def save_actuals(project_id: int, body: ActualsIn, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user)
    by_id = {i.id: i for i in e.items}
    changed = 0
    for x in body.lines:
        it = by_id.get(int(x.get("id", 0)))
        if not it:
            continue
        v = x.get("actual_quantity")
        it.actual_quantity = None if v in (None, "") else Decimal(str(max(0.0, float(v))))
        changed += 1
    _log(db, e, user, "actuals_saved", f"{changed} line(s)")
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


def _next_invoice_no(db: Session, date_str: str, full: bool) -> str:
    yy = (date_str or _now().strftime("%Y"))[2:4]
    prefix = f"S4CTI{yy}-"
    seqs = [int(m.group(1)) for (no,) in db.query(EstimationInvoice.invoice_no).filter(EstimationInvoice.invoice_no.like(prefix + "%")).all()
            if (m := re.match(rf"{prefix}(\d+)", no))]
    return f"{prefix}{(max(seqs) + 1 if seqs else 1):04d}{'F' if full else 'P'}"


@router.post("/project/{project_id}/invoices")
def create_invoice(project_id: int, body: InvoiceIn, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user, invoice=True)
    if not is_manager(user):
        raise HTTPException(403, "Only the Estimation Manager or an Admin can create invoices.")
    if not (p.actual_pages or 0) > 0:
        raise HTTPException(400, "Actual pages is 0 for this project. Update the actual page count before creating an invoice.")
    if body.currency not in _curs(db):
        raise HTTPException(400, "Select a currency.")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", body.invoice_date or ""):
        raise HTTPException(400, "Invoice display date is required.")
    cats, types = _cats(db), _types(db)
    lines = [x for x in body.items if x.category in cats]
    total = sum((Decimal(str(max(0, x.price))) * Decimal(str(max(0, x.quantity))) for x in lines), Decimal("0"))
    if not lines or total <= 0:
        raise HTTPException(400, "Nothing to invoice.")
    already = sum((v.total or 0) for v in e.invoices)
    full = (already + total) >= (e.total or 0) - Decimal("0.005")
    v = EstimationInvoice(invoice_no=_next_invoice_no(db, body.invoice_date, full), invoice_date=body.invoice_date,
                          currency=body.currency, total=total, kind="F" if full else "P", terms=(body.terms or "").strip() or None,
                          created_by=user.username)
    for n, x in enumerate(lines):
        v.items.append(EstimationInvoiceItem(
            sort_order=n, line_item_no=x.line_item_no, category=x.category, item=x.item.strip(),
            type=x.type if x.type in types else None, price=Decimal(str(max(0, x.price))), unit=x.unit,
            quantity=Decimal(str(max(0, x.quantity))), est_total=None if x.est_total is None else Decimal(str(x.est_total)),
            note=x.note))
    e.invoices.append(v)
    db.flush()
    _log(db, e, user, "invoice_created", f"{v.invoice_no} · {v.currency} {total:.2f}")
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


@router.delete("/project/{project_id}/invoices/{invoice_id}")
def delete_invoice(project_id: int, invoice_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    p, e = _billing_estimation(db, project_id, user, invoice=True)
    if not is_manager(user):
        raise HTTPException(403, "Only the Estimation Manager or an Admin can delete invoices.")
    v = next((x for x in e.invoices if x.id == invoice_id), None)
    if not v:
        raise HTTPException(404, "Invoice not found")
    if v is not e.invoices[-1]:
        raise HTTPException(400, "Only the latest invoice can be deleted.")
    _log(db, e, user, "invoice_deleted", v.invoice_no)
    e.invoices.remove(v)
    db.commit(); db.refresh(e)
    return _billing_out(db, p, e, user)


# ── report: monthly money (Estimation team) ────────────────────────────────────────────────────────────────────
@router.get("/report")
def report(year: Optional[int] = None, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    """Per month of `year`, per currency:
        sent      value of estimates sent to the PM that month (first send), and how many
        invoiced  invoice totals by invoice date  → the money gained
    Plus now: pending (sent but not fully invoiced), draft (not sent yet), and one row per project."""
    if not is_team(user):
        raise HTTPException(403, "Only the Estimation team can see the report.")
    year = year or datetime.now(timezone.utc).year
    ests = db.query(Estimation).all()
    projects = {p.id: p for p in db.query(Project).filter(Project.id.in_([e.project_id for e in ests] or [0])).all()}
    months: dict = {}
    years = {year}
    now_totals: dict = {}
    pending_books, by_project = [], []

    def cell(cur, m):
        return months.setdefault(cur, [{"sent": 0.0, "invoiced": 0.0, "sent_count": 0, "invoice_count": 0}
                                       for _ in range(12)])[m - 1]

    for e in ests:
        cur, total = e.currency or "USD", float(e.total or 0)
        invoiced = float(sum((i.total or 0) for i in e.invoices))
        sent = e.status in ("sent_to_pm", "accepted")
        nt = now_totals.setdefault(cur, {"pending": 0.0, "draft": 0.0})
        first_sent = min((h.at for h in e.history if h.action == "sent_to_pm" and h.at), default=None)
        if first_sent:
            years.add(first_sent.year)
            if first_sent.year == year:
                c = cell(cur, first_sent.month); c["sent"] += total; c["sent_count"] += 1
        for i in e.invoices:
            try:
                iy, im = int(i.invoice_date[:4]), int(i.invoice_date[5:7])
            except (TypeError, ValueError):
                continue
            years.add(iy)
            if iy == year:
                c = cell(i.currency or cur, im); c["invoiced"] += float(i.total or 0); c["invoice_count"] += 1
        pending = round(total - invoiced, 2) if sent else None
        if not sent:
            nt["draft"] += total
        elif pending > 0.005:
            nt["pending"] += pending
        p = projects.get(e.project_id)
        row = {"project_id": e.project_id, "code": p.project_code if p else "",
               "title": (p.project_title or p.project_code) if p else "", "client": p.client_name if p else "",
               "estimation_no": _display_no(e), "currency": cur, "status": e.status,
               "status_label": STATUS_LABEL.get(e.status, e.status), "total": total, "invoiced": invoiced,
               "pending": pending, "invoice_count": len(e.invoices),
               "created_at": e.created_at.isoformat() if e.created_at else None,
               "sent_at": first_sent.isoformat() if first_sent else None}
        by_project.append(row)
        if sent and pending > 0.005:
            pending_books.append(row)
    pending_books.sort(key=lambda b: -b["pending"])
    by_project.sort(key=lambda b: (b["code"] or "").lower())
    return {"year": year, "years": sorted(years, reverse=True), "months": months, "now": now_totals,
            "pending_books": pending_books, "projects": by_project}


@router.get("/project/{project_id}/pdf")
def estimate_pdf_file(project_id: int, preview_send: bool = False, db: Session = Depends(database.get_db),
                      user=Depends(get_current_user)):
    """The estimate as a PDF – same file the PM gets by mail. Same access as viewing the estimate.
    preview_send=1: the file exactly as "Send to PM" will mail it (a resend after Revise gets the next R number)."""
    data = get_for_project(project_id, db, user)      # raises 403/404 like the page does
    if not data.get("estimation"):
        raise HTTPException(404, "No estimate yet.")
    if not (data["project"].get("pages") or 0) > 0:
        raise HTTPException(400, "Estimated pages is 0 for this project. Update the estimated page count first.")
    if preview_send:
        e = db.query(Estimation).filter(Estimation.project_id == project_id).first()
        if e and e.sent_at:
            data["estimation"]["estimation_no"] = f"{e.estimation_no}-R{(e.revision or 0) + 1}"
            data["estimation"]["revision"] = (e.revision or 0) + 1
    cfg = settings(db)
    pdf = estimate_pdf(data["project"], data["estimation"], _company(cfg, "estimation", data["project"].get("billing_location")),
                       (cfg.get("email") or {}).get("app_url") or "http://10.1.6.72:8085")
    name = f"Estimate_{data['estimation']['estimation_no']}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


def _company(cfg: dict, kind: str, location: Optional[str]) -> dict:
    """The company printed on a project's PDFs – the SAME for the estimate, the invoice and the billing notes
    (`kind` is kept for callers but no longer changes the company).
    Defaults: name / address / logo from company_estimation, signatory + signature from company_invoice.
    The project's Billing Location block overrides every field it fills in (name, address, logo, bank …).
    Bank details (pay_by) come only from the Billing Location, so an invoice never shows another company's bank."""
    est = dict(cfg.get("company_estimation") or {})
    inv = dict(cfg.get("company_invoice") or {})
    base = {
        "name": est.get("name") or inv.get("name") or "",
        "address": est.get("address") or [],
        "logo_url": est.get("logo_url") or inv.get("logo_url") or "",
        "signatory": inv.get("signatory") or "", "signatory_title": inv.get("signatory_title") or "",
        "signature_url": inv.get("signature_url") or "",
        "pay_by_title": "", "pay_by": [], "sign_for": "",
    }
    loc = ((cfg.get("billing_locations") or {}).get((location or "").strip()) or {})
    if (loc.get("name") or "").strip():
        base["address"] = []        # a location with its own company never borrows the default company's address
    for k, v in loc.items():
        if v not in (None, "", [], {}):
            base[k] = v
    if not base.get("sign_for"):
        base["sign_for"] = base["name"]
    return base


def _pdf_response(pdf: bytes, name: str) -> Response:
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.get("/project/{project_id}/billing/pdf")
def billing_notes_pdf_file(project_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    """Billing Notes as a PDF (Estimation team)."""
    p, e = _billing_estimation(db, project_id, user)
    cfg = settings(db)
    pdf = billing_notes_pdf(_billing_out(db, p, e, user), _company(cfg, "estimation", p.billing_location),
                            (cfg.get("email") or {}).get("app_url") or "http://10.1.6.72:8085")
    return _pdf_response(pdf, f"Billing_Notes_{p.project_code}.pdf")


@router.get("/project/{project_id}/invoices/{invoice_id}/pdf")
def invoice_pdf_file(project_id: int, invoice_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user)):
    """One invoice as a PDF (Estimation team)."""
    p, e = _billing_estimation(db, project_id, user)
    data = _billing_out(db, p, e, user)
    data["est_items"] = [{"category": i.category, "item": i.item, "quantity": float(i.quantity or 0), "price": float(i.price or 0)} for i in (e.items or [])]
    v = next((x for x in data["invoices"] if x["id"] == invoice_id), None)
    if not v:
        raise HTTPException(404, "Invoice not found")
    cfg = settings(db)
    pdf = invoice_pdf(data, invoice_id, _company(cfg, "invoice", p.billing_location), (cfg.get("email") or {}).get("app_url") or "http://10.1.6.72:8085")
    return _pdf_response(pdf, f"Invoice_{v['invoice_no']}.pdf")

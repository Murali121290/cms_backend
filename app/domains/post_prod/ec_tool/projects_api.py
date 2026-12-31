"""EC Tool projects API: projects, batches (read in the background), merge, versioned outputs, files, dashboard.

Who sees what: the EC Tool itself is for Admins and Project / Account Managers mapped to WKH (router.check_access);
a project is visible when its client is in the user's client access (User details), Admins see all.
A project is changed by its owner, its assignee or an Admin; others see it read-only (Team view).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.domains.auth.rbac_config import customer_tokens, get_user_access_level
from app.domains.clients.models import Client

from . import store
from .castoff import castoff
from .grouping import CH_NAME, group, merge
from .models import EcBatch, EcFile, EcProject, EcRun
from .msp import apply_msp
from .projects import apply_batch, carry_edits, figures, plan_batch, unique_rels
from .router import MAX_TOTAL_BYTES, TEMPLATE_PATH, template_bytes, _analyze, _word_files, check_access
from .xlsx_patch import TemplateError, fill_template

logger = logging.getLogger("app.post_prod.ec_tool.projects")
router = APIRouter(prefix="/ec-tool", tags=["EC Tool projects"])

SESSION = SessionLocal  # tests point this at their own database
RUN_INLINE = False  # tests: read batches in the request instead of a background thread
STALE_AFTER = timedelta(minutes=15)  # a running run with no heartbeat this long was stopped (server restart)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(d: datetime | None) -> str | None:
    return d.replace(microsecond=0).isoformat() + "Z" if d else None


def _uname(user) -> str:
    full = " ".join(x for x in (getattr(user, "first_name", None), getattr(user, "last_name", None)) if x)
    return full or getattr(user, "username", "") or ""


def _is_admin(user) -> bool:
    return get_user_access_level(user) == "Admin"


# ---- client access

def _client_rows(db: Session):
    return db.query(Client.id, Client.company, Client.division, Client.name_company).all()


def _access(db: Session, user) -> set[str] | None:
    """Lower-case client names / codes the user may see (None = all, Admin), widened through the Clients table."""
    if _is_admin(user):
        return None
    tokens = set(customer_tokens(user))
    for _cid, comp, div, name in _client_rows(db):
        row = {t.strip().lower() for t in (comp, div, name) if isinstance(t, str) and t.strip()}
        if row & tokens:
            tokens |= row
    return tokens


def _visible(p: EcProject, acc: set[str] | None) -> bool:
    return acc is None or bool({(p.client or "").strip().lower(), (p.client_code or "").strip().lower()} & acc)


def _can_edit(p: EcProject, user) -> bool:
    return _is_admin(user) or p.owner_id == getattr(user, "id", None) or (
        bool(p.assignee) and p.assignee.strip().lower() in {_uname(user).lower(), (getattr(user, "username", "") or "").lower()})


def _project(db: Session, pid: int, user, edit: bool = False) -> EcProject:
    p = db.query(EcProject).filter(EcProject.id == pid, EcProject.is_deleted.is_(False)).first()
    if not p or not _visible(p, _access(db, user)):
        raise HTTPException(status_code=404, detail="Project not found.")
    if edit and not _can_edit(p, user):
        raise HTTPException(status_code=403, detail="Only the project's owner, its assignee or an Admin can change it.")
    return p


def _expire_stale(db: Session) -> None:
    cut = _now() - STALE_AFTER
    rows = db.query(EcRun).filter(EcRun.status == "running").all()
    changed = False
    for r in rows:
        if (r.heartbeat_at or r.started_at) < cut:
            r.status, r.finished_at, r.error = "failed", r.heartbeat_at or r.started_at, "Stopped: no progress for 15 minutes (server restarted?)"
            if r.batch_id:
                b = db.get(EcBatch, r.batch_id)
                if b and b.status == "reading":
                    b.status = "failed"
            changed = True
    if changed:
        db.commit()


# ---- serializers

def _pj(p: EcProject, user, db: Session | None = None, last_run=None, batches: int | None = None) -> dict:
    return {
        "id": p.id, "client": p.client, "client_code": p.client_code, "title": p.title, "edition": p.edition, "isbn": p.isbn,
        "author": p.author, "expected_chapters": p.expected_chapters, "assignee": p.assignee, "setup": p.setup or {},
        "chapters": p.chapters, "latest_version": p.latest_version, "output_stale": p.output_stale, "status": p.status,
        "owner_id": p.owner_id, "owner_name": p.owner_name, "created_at": _iso(p.created_at), "updated_at": _iso(p.updated_at),
        "mine": p.owner_id == getattr(user, "id", None), "can_edit": _can_edit(p, user), "files_purged": p.files_purged,
        "last_run": _run(last_run) if last_run else None, "batches": batches,
    }


def _run(r: EcRun, project: EcProject | None = None) -> dict:
    d = {"id": r.id, "project_id": r.project_id, "batch_id": r.batch_id, "kind": r.kind, "status": r.status,
         "progress": round(r.progress or 0, 3), "message": r.message, "user_id": r.user_id, "user_name": r.user_name,
         "files": r.files, "chapters": r.chapters, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
         "duration_s": r.duration_s if r.duration_s is not None else (
             round((_now() - r.started_at).total_seconds(), 1) if r.status == "running" else None),
         "error": r.error, "output_version": r.output_version}
    if project is not None:
        d.update({"project_title": project.title, "project_edition": project.edition, "client": project.client})
    return d


def _bj(b: EcBatch) -> dict:
    return {"id": b.id, "n": b.n, "label": b.label, "status": b.status, "user_name": b.user_name, "files": b.files,
            "n_new": b.n_new, "n_replaced": b.n_replaced, "n_updated": b.n_updated, "n_kept": b.n_kept,
            "summary": b.summary or {}, "output_version": b.output_version, "created_at": _iso(b.created_at), "merged_at": _iso(b.merged_at)}


def _fj(f: EcFile) -> dict:
    note = f.note
    try:
        note = json.loads(f.note) if f.note and f.note.startswith("{") else f.note
    except ValueError:
        pass
    return {"id": f.id, "batch_id": f.batch_id, "role": f.role, "rel": f.rel, "name": Path(f.rel).name, "size": f.size,
            "version": f.version, "state": f.state, "note": note, "created_at": _iso(f.created_at)}


def _light(c: dict) -> dict:
    """A chapter for lists (no evidence, no per-item text)."""
    return {"sheet": c.get("sheet"), "title": c.get("title"), "author": c.get("author"), "files": c.get("files") or [],
            "batch": c.get("batch"), "batches": c.get("batches") or [], "origin": c.get("origin"), "msp": c.get("msp"),
            "refs": c.get("refs"), "tables": c.get("tables"), "boxes": c.get("boxes"), "figs": len(c.get("art") or []),
            "perms": sum(1 for p in c.get("perms") or [] if p.get("include")),
            "flags": sum(1 for f in c.get("flags") or [] if not f.get("done")),
            "pkey": c.get("pkey"), "reviewed": c.get("reviewed")}


# ---- clients the user may make projects for

@router.get("/clients")
def clients(db: Session = Depends(get_db), user=Depends(check_access)):
    acc = _access(db, user)
    out = []
    for cid, comp, div, name in _client_rows(db):
        row = {t.strip().lower() for t in (comp, div, name) if isinstance(t, str) and t.strip()}
        if acc is None or row & acc:
            out.append({"id": cid, "name": comp or name or div, "code": div})
    out.sort(key=lambda c: (c["name"] or "").lower())
    return out


# ---- projects

class ProjectIn(BaseModel):
    client_id: int | None = None
    client: str = ""
    client_code: str = ""
    title: str
    edition: str = ""
    isbn: str = ""
    author: str = ""
    expected_chapters: int | None = None
    assignee: str = ""
    setup: dict = {}
    copy_setup_from: int | None = None


@router.get("/projects")
def list_projects(scope: str = "me", db: Session = Depends(get_db), user=Depends(check_access)):
    _expire_stale(db)
    acc = _access(db, user)
    q = db.query(EcProject).filter(EcProject.is_deleted.is_(False)).order_by(EcProject.updated_at.desc())
    rows = [p for p in q.all() if _visible(p, acc)]
    if scope != "team":  # My projects: the ones I own or am assigned to
        me = {_uname(user).lower(), (getattr(user, "username", "") or "").lower()} - {""}
        rows = [p for p in rows if p.owner_id == user.id or (p.assignee or "").strip().lower() in me]
    ids = [p.id for p in rows]
    last: dict[int, EcRun] = {}
    nb: dict[int, int] = {}
    if ids:
        for r in db.query(EcRun).filter(EcRun.project_id.in_(ids)).order_by(EcRun.started_at.asc()).all():
            last[r.project_id] = r
        for pid, n in db.query(EcBatch.project_id, func.count(EcBatch.id)).filter(
                EcBatch.project_id.in_(ids), EcBatch.status.in_(("merged", "review", "reading"))).group_by(EcBatch.project_id).all():
            nb[pid] = n
    return [_pj(p, user, last_run=last.get(p.id), batches=nb.get(p.id, 0)) for p in rows]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db), user=Depends(check_access)):
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="Give the book title.")
    acc = _access(db, user)
    client, code = body.client.strip(), body.client_code.strip()
    if body.client_id:
        row = db.get(Client, body.client_id)
        if not row:
            raise HTTPException(status_code=400, detail="Unknown client.")
        client, code = row.company or row.name_company or "", row.division or ""
    if not client and not code:
        raise HTTPException(status_code=400, detail="Choose the client.")
    if acc is not None and not ({client.lower(), code.lower()} & acc):
        raise HTTPException(status_code=403, detail="That client is not in your client access (User details).")
    setup = dict(body.setup or {})
    if body.copy_setup_from:
        src = _project(db, body.copy_setup_from, user)
        setup = {**(src.setup or {}), **setup}
    p = EcProject(client=client, client_code=code, title=body.title.strip(), edition=body.edition.strip() or None,
                  isbn=re.sub(r"[\s\-]", "", body.isbn) or None, author=body.author.strip() or None,
                  expected_chapters=body.expected_chapters, assignee=body.assignee.strip() or None, setup=setup,
                  owner_id=user.id, owner_name=_uname(user), status="new")
    db.add(p)
    db.commit()
    db.refresh(p)
    return _pj(p, user, batches=0)


class ProjectPatch(BaseModel):
    title: str | None = None
    edition: str | None = None
    isbn: str | None = None
    author: str | None = None
    expected_chapters: int | None = None
    assignee: str | None = None
    setup: dict | None = None
    status: str | None = None


@router.patch("/projects/{pid}")
def patch_project(pid: int, body: ProjectPatch, db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user, edit=True)
    for k in ("title", "edition", "author", "assignee", "expected_chapters"):
        v = getattr(body, k)
        if v is not None:
            setattr(p, k, v.strip() if isinstance(v, str) else v)
    if body.isbn is not None:
        p.isbn = re.sub(r"[\s\-]", "", body.isbn) or None
    if body.status in ("new", "in_progress", "complete"):
        p.status = body.status
    if body.setup is not None and body.setup != (p.setup or {}):
        p.setup = body.setup
        if p.latest_version:
            p.output_stale = True
    db.commit()
    return _pj(p, user)


@router.delete("/projects/{pid}")
def delete_project(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user, edit=True)
    p.is_deleted = True
    db.commit()
    return {"ok": True}


@router.post("/projects/{pid}/purge")
def purge_project(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    """Admins: delete the stored files of a deleted project (the record and its runs stay for the dashboard)."""
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Only an Admin can purge stored files.")
    p = db.get(EcProject, pid)
    if not p or not p.is_deleted:
        raise HTTPException(status_code=400, detail="Delete the project first.")
    store.purge(pid)
    p.files_purged = True
    db.commit()
    return {"ok": True}


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    _expire_stale(db)
    p = _project(db, pid, user)
    batches = db.query(EcBatch).filter(EcBatch.project_id == pid).order_by(EcBatch.n.desc()).all()
    runs = db.query(EcRun).filter(EcRun.project_id == pid).order_by(EcRun.started_at.desc()).all()
    files = db.query(EcFile).filter(EcFile.project_id == pid).order_by(EcFile.created_at.asc(), EcFile.id.asc()).all()
    state = store.load_state(pid) if not p.files_purged else {"chapters": []}
    return {"project": _pj(p, user, last_run=runs[0] if runs else None, batches=sum(1 for b in batches if b.status == "merged")),
            "batches": [_bj(b) for b in batches], "runs": [_run(r) for r in runs], "files": [_fj(f) for f in files],
            "chapters": [_light(c) for c in state.get("chapters") or []]}


@router.get("/projects/{pid}/state")
def get_state(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user)
    st = store.load_state(pid)
    return {"project": _pj(p, user), "chapters": st.get("chapters") or [], "files": st.get("files") or [],
            "grouping": st.get("grouping"), "overrides": st.get("overrides") or {}, "art_meta": st.get("art_meta") or [],
            "pickups": st.get("pickups"), "book": st.get("book") or (p.setup or {}).get("book") or {}}


class StateIn(BaseModel):
    chapters: list[dict] | None = None
    art_meta: list[dict] | None = None
    pickups: dict | None = None
    book: dict | None = None


@router.put("/projects/{pid}/state")
def put_state(pid: int, body: StateIn, db: Session = Depends(get_db), user=Depends(check_access)):
    """Step 2 edits, saved as the user works (debounced in the page)."""
    p = _project(db, pid, user, edit=True)
    with store.state_lock(pid):
        st = store.load_state(pid)
        keys = {c.get("pkey") for c in st.get("chapters") or []}
        kept: list = []
        if body.chapters is not None:
            if {c.get("pkey") for c in body.chapters} != keys:
                raise HTTPException(status_code=409, detail="The project's chapters changed (another batch was merged) — reload the project.")
            # a chapter changed in review (or re-read) after this page loaded it: keep the stored one, the page reloads it
            stored = {c.get("pkey"): c for c in st.get("chapters") or []}
            out = []
            for c in body.chapters:
                o = stored.get(c.get("pkey"))
                if o and int(o.get("rrev") or 0) > int(c.get("rrev") or 0):
                    out.append(o)
                    kept.append(c.get("pkey"))
                else:
                    out.append(c)
            st["chapters"] = out
        for k in ("art_meta", "pickups", "book"):
            v = getattr(body, k)
            if v is not None:
                st[k] = v
        store.save_state(pid, st)
    if p.latest_version:
        p.output_stale = True
    p.updated_at = _now()
    db.commit()
    return {"ok": True, "output_stale": p.output_stale, "kept_review": kept}


class RegroupIn(BaseModel):
    overrides: dict = {}
    structure: str = ""


@router.post("/projects/{pid}/regroup")
def regroup_project(pid: int, body: RegroupIn, db: Session = Depends(get_db), user=Depends(check_access)):
    """Files → sheets again (a role or sheet changed); edits move with their sheet."""
    p = _project(db, pid, user, edit=True)
    with store.state_lock(pid):
        st = store.load_state(pid)
        setup = dict(p.setup or {})
        if body.structure:
            setup["structure"] = body.structure
            p.setup = setup
        files = st.get("files") or []
        g = group(files, setup.get("structure") or None, body.overrides)
        fresh = merge(files, g, setup.get("naming") or "id_title")
        apply_msp(fresh, setup.get("msp") or {})
        rows = {r["rel"]: r for r in g["rows"]}
        old = {c.get("pkey"): c for c in st.get("chapters") or []}
        batch_of = {(f.get("rel") or f.get("file")): f.get("batch") for f in files}
        out = []
        for c in fresh:
            c["pkey"] = rows[c["files"][0]]["key"]
            o = old.get(c["pkey"])
            ch = carry_edits(o, c)[0] if o else c
            ch["batches"] = sorted({b for b in (batch_of.get(r) for r in ch.get("files") or []) if b})
            ch["batch"] = (o or {}).get("batch") or (ch["batches"][-1] if ch["batches"] else None)
            ch["origin"] = (o or {}).get("origin") or "new"
            out.append(ch)
        st.update({"chapters": out, "grouping": g, "overrides": body.overrides})
        store.save_state(pid, st)
    p.chapters = len(out)
    if p.latest_version:
        p.output_stale = True
    db.commit()
    return {"chapters": out, "grouping": g}


# ---- batches

def _hash_known(db: Session, pid: int) -> dict[str, EcFile]:
    return {f.sha256: f for f in db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "input",
                                                         EcFile.state == "active").all() if f.sha256}


class PrecheckIn(BaseModel):
    files: list[dict] = []  # [{name, size, sha256?}]


@router.post("/projects/{pid}/precheck")
def precheck(pid: int, body: PrecheckIn, db: Session = Depends(get_db), user=Depends(check_access)):
    """Before reading: which chosen files look already in the project (same file, or a chapter it has)."""
    _project(db, pid, user)
    known = _hash_known(db, pid)
    batch_n = {b.id: b.n for b in db.query(EcBatch).filter(EcBatch.project_id == pid).all()}
    st = store.load_state(pid)
    by_n = {}
    for c in st.get("chapters") or []:
        if isinstance(c.get("n"), int) and str(c.get("pkey", "")).startswith("ch:"):
            by_n[c["n"]] = c
    out = []
    for f in body.files:
        name = str(f.get("name") or "")
        k = known.get(str(f.get("sha256") or ""))
        if k:
            out.append({"name": name, "state": "same", "msg": f"Same file as batch {batch_n.get(k.batch_id, '?')} ({Path(k.rel).name}) — not read again"})
            continue
        m = None
        for part in reversed(re.split(r"[\\/]+", name)):
            m = CH_NAME.search(part) or re.match(r"^\D{0,12}?(\d{1,3})(?!\d)", part)
            if m:
                break
        n = int(m.group(1)) if m else None
        c = by_n.get(n) if n is not None else None
        if c:
            out.append({"name": name, "state": "repeat", "msg": f"{c.get('sheet')} is already in the project (batch {c.get('batch') or '?'})"})
        else:
            out.append({"name": name, "state": "new", "msg": ""})
    return out


def _heartbeat(db: Session, run: EcRun, progress: float, msg: str) -> None:
    run.progress, run.message, run.heartbeat_at = progress, msg[:500], _now()
    db.commit()


def _read_job(run_id: int, batch_id: int, pid: int, uploads: list[tuple[str, bytes]], ai: bool) -> None:
    db = SESSION()
    run = db.get(EcRun, run_id)
    batch = db.get(EcBatch, batch_id)
    t0 = time.monotonic()
    try:
        p = db.get(EcProject, pid)
        setup = p.setup or {}
        _heartbeat(db, run, 0.02, "Checking the files")
        docs, converted, conv_errors = _word_files(uploads)
        if not docs:
            raise RuntimeError("No readable Word files: " + "; ".join(conv_errors[:5]))
        per_file: list[dict] = []
        step = 4
        for i in range(0, len(docs), step):
            chunk = docs[i:i + step]
            _heartbeat(db, run, 0.05 + 0.85 * i / len(docs), f"Reading {chunk[0][0].split('/')[-1]} ({i + 1}–{i + len(chunk)} of {len(docs)})")
            per_file += _analyze(chunk, ai, converted, (setup.get("msp") or {}).get("method") == "layout")
        per_file.sort(key=lambda c: (c.get("n") is None, c.get("n") or 0, c.get("file") or ""))
        state = store.load_state(pid)
        unique_rels(state.get("files") or [], per_file, batch.n)
        _heartbeat(db, run, 0.95, "Comparing with the project")
        plan = plan_batch(state, per_file, setup.get("structure") or None)
        store.batch_json(pid, batch.n, "read", {"files": per_file, "conversion": {"converted": len(converted), "errors": conv_errors}})
        plan_out = {k: v for k, v in plan.items() if k != "grouping"}
        plan_out["sheets"] = {r["key"]: r["sheet"] for r in plan["grouping"]["rows"] if r["logged"]}
        plan_out["conversion"] = {"converted": len(converted), "errors": conv_errors}
        batch.summary = {**(batch.summary or {}), "plan": plan_out}
        batch.status = "review"
        run.status, run.progress, run.message = "done", 1.0, f"{len(per_file)} file(s) read"
        run.chapters = len({r["key"] for r in plan["grouping"]["rows"] if r["logged"] and r["rel"] in {f["rel"] for f in per_file}})
    except Exception as exc:  # recorded on the run; the dashboard shows it
        logger.exception("EC Tool batch read failed")
        db.rollback()
        run = db.get(EcRun, run_id)
        batch = db.get(EcBatch, batch_id)
        run.status, run.error = "failed", str(getattr(exc, "detail", None) or exc)[:2000]
        batch.status = "failed"
    finally:
        run.finished_at = _now()
        run.heartbeat_at = run.finished_at
        run.duration_s = round(time.monotonic() - t0, 1)
        db.commit()
        db.close()


@router.post("/projects/{pid}/batches")
async def add_batch(pid: int, files: list[UploadFile] = File(...), label: str = Form(""), ai: bool = Form(False),
                    db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user, edit=True)
    if p.files_purged:
        raise HTTPException(status_code=400, detail="This project's files were purged.")
    if db.query(EcBatch).filter(EcBatch.project_id == pid, EcBatch.status.in_(("reading", "review"))).first():
        raise HTTPException(status_code=409, detail="A batch of this project is still being read or waits for its merge — finish or discard it first.")
    uploads, total = [], 0
    for f in files:
        data = await f.read()
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="Upload is larger than 200 MB.")
        uploads.append((store.safe_rel(f.filename or "upload"), data))
    n = (db.query(func.max(EcBatch.n)).filter(EcBatch.project_id == pid).scalar() or 0) + 1
    b = EcBatch(project_id=pid, n=n, label=label.strip() or None, status="reading", user_id=user.id, user_name=_uname(user), files=len(uploads))
    db.add(b)
    db.flush()
    known = _hash_known(db, pid)
    base = store.project_dir(pid) / f"batch_{n}" / "input"
    to_read, dup = [], []
    for rel, data in uploads:
        h = store.sha256(data)
        path = store.save(base, rel, data)
        same = known.get(h)
        db.add(EcFile(project_id=pid, batch_id=b.id, role="input", rel=rel, stored=store.rel_to_root(path), size=len(data), sha256=h,
                      state="duplicate" if same else "active", note=f"same file as {Path(same.rel).name}" if same else None))
        if same:
            dup.append(rel)
        else:
            to_read.append((rel, data))
            known[h] = SimpleNamespace(rel=rel, batch_id=b.id)  # the same file twice in one upload
    b.summary = {"duplicates": dup}
    run = EcRun(project_id=pid, batch_id=b.id, kind="read", status="running", user_id=user.id, user_name=_uname(user),
                files=len(to_read), started_at=_now(), heartbeat_at=_now(), message="Queued")
    db.add(run)
    p.status = "in_progress"
    p.updated_at = _now()
    db.commit()
    if not to_read:
        run.status, run.finished_at, run.duration_s, run.error = "failed", _now(), 0, "Every file is already in the project (same files)."
        b.status = "failed"
        db.commit()
    elif RUN_INLINE:
        _read_job(run.id, b.id, pid, to_read, ai)
    else:
        threading.Thread(target=_read_job, args=(run.id, b.id, pid, to_read, ai), daemon=True, name=f"ec-batch-{b.id}").start()
    db.refresh(run)
    db.refresh(b)
    return {"batch": _bj(b), "run": _run(run)}


@router.get("/runs/{rid}")
def get_run(rid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    _expire_stale(db)
    r = db.get(EcRun, rid)
    if not r:
        raise HTTPException(status_code=404, detail="Run not found.")
    p = _project(db, r.project_id, user)
    out = _run(r, p)
    if r.batch_id:
        out["batch"] = _bj(db.get(EcBatch, r.batch_id))
    return out


class MergeIn(BaseModel):
    decisions: dict = {}  # {sheet key: replace | keep}


@router.post("/batches/{bid}/merge")
def merge_batch(bid: int, body: MergeIn, db: Session = Depends(get_db), user=Depends(check_access)):
    b = db.get(EcBatch, bid)
    if not b:
        raise HTTPException(status_code=404, detail="Batch not found.")
    p = _project(db, b.project_id, user, edit=True)
    if b.status != "review":
        raise HTTPException(status_code=409, detail=f"This batch is '{b.status}', not waiting for its merge.")
    read = store.batch_json(p.id, b.n, "read") or {}
    with store.state_lock(p.id):
        state = store.load_state(p.id)
        new_state, summary = apply_batch(state, read.get("files") or [], body.decisions, p.setup or {}, b.n)
        store.save_state(p.id, new_state)
    replaced = set(summary["dropped_old"])
    not_used = set(summary["not_used"])
    for f in db.query(EcFile).filter(EcFile.project_id == p.id, EcFile.role == "input").all():
        if f.state == "active" and f.batch_id != b.id and f.rel in replaced:
            f.state, f.note = "replaced", f"replaced in batch {b.n}"
        elif f.batch_id == b.id and f.state == "active" and f.rel in not_used:
            f.state, f.note = "not_used", "kept the earlier file"
    b.status, b.merged_at = "merged", _now()
    b.n_new, b.n_replaced, b.n_updated, b.n_kept = (len(summary[k]) for k in ("new", "replaced", "updated", "kept"))
    b.summary = {**(b.summary or {}), "merge": summary, "decisions": body.decisions}
    p.chapters = len(new_state["chapters"])
    p.output_stale = True
    p.updated_at = _now()
    db.commit()
    return {"batch": _bj(b), "summary": summary, "chapters": [_light(c) for c in new_state["chapters"]]}


@router.post("/batches/{bid}/discard")
def discard_batch(bid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    b = db.get(EcBatch, bid)
    if not b:
        raise HTTPException(status_code=404, detail="Batch not found.")
    _project(db, b.project_id, user, edit=True)
    if b.status not in ("review", "failed"):
        raise HTTPException(status_code=409, detail="Only a batch waiting for its merge (or a failed one) can be discarded.")
    b.status = "discarded"
    for f in db.query(EcFile).filter(EcFile.batch_id == b.id).all():
        f.state = "not_used"
    db.commit()
    return {"batch": _bj(b)}


@router.get("/batches/{bid}")
def get_batch(bid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    b = db.get(EcBatch, bid)
    if not b:
        raise HTTPException(status_code=404, detail="Batch not found.")
    _project(db, b.project_id, user)
    run = db.query(EcRun).filter(EcRun.batch_id == bid, EcRun.kind == "read").order_by(EcRun.id.desc()).first()
    return {"batch": _bj(b), "run": _run(run) if run else None}


# ---- template and outputs

def _template_bytes(db: Session, pid: int) -> tuple[bytes, str]:
    t = db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "template", EcFile.state == "active").order_by(EcFile.id.desc()).first()
    if t:
        return store.abs_path(t.stored).read_bytes(), Path(t.rel).name
    return template_bytes(), TEMPLATE_PATH.name


@router.post("/projects/{pid}/template")
async def set_template(pid: int, file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user, edit=True)
    name = store.safe_rel(file.filename or "template.xlsx").split("/")[-1]
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="The template must be an .xlsx file.")
    data = await file.read()
    for old in db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "template", EcFile.state == "active").all():
        old.state = "replaced"
    path = store.save(store.project_dir(pid) / "template", f"{int(time.time())}_{name}", data)
    db.add(EcFile(project_id=pid, role="template", rel=name, stored=store.rel_to_root(path), size=len(data), sha256=store.sha256(data)))
    if p.latest_version:
        p.output_stale = True
    db.commit()
    return {"ok": True, "name": name}


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")[:40] or "Book"


@router.post("/projects/{pid}/build")
async def build_project(pid: int, book: str = Form(""), size_to_g: bool = Form(True), db: Session = Depends(get_db), user=Depends(check_access)):
    """Fill the template with ALL the project's chapters and save it as the next output version."""
    p = _project(db, pid, user, edit=True)
    st = store.load_state(pid)
    chapters = st.get("chapters") or []
    if not chapters:
        raise HTTPException(status_code=400, detail="The project has no chapters yet — add a batch first.")
    try:
        details = json.loads(book) if book.strip() else (st.get("book") or (p.setup or {}).get("book") or {})
        if not isinstance(details, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="'book' must be a JSON object of book details.")
    last_batch = db.query(EcBatch).filter(EcBatch.project_id == pid, EcBatch.status == "merged").order_by(EcBatch.n.desc()).first()
    run = EcRun(project_id=pid, batch_id=last_batch.id if last_batch else None, kind="build", status="running", user_id=user.id,
                user_name=_uname(user), chapters=len(chapters), started_at=_now(), heartbeat_at=_now(), message="Filling the template")
    db.add(run)
    db.commit()
    t0 = time.monotonic()
    out = [{**c, "art": [{k: v for k, v in a.items() if k not in ("files", "checks")} | ({} if size_to_g else {"size": ""})
                         for a in c.get("art") or []]} for c in chapters]
    try:
        tpl, _tname = _template_bytes(db, pid)
        result = await run_in_threadpool(fill_template, tpl, out, details, True)
    except (TemplateError, Exception) as exc:
        run.status, run.error, run.finished_at = "failed", str(exc)[:2000], _now()
        run.duration_s = round(time.monotonic() - t0, 1)
        db.commit()
        raise HTTPException(status_code=400 if isinstance(exc, TemplateError) else 500, detail=str(exc))
    v = (p.latest_version or 0) + 1
    name = f"EC_Log_{_slug(p.title)}_v{v}_{datetime.now():%d-%b-%y}.xlsx"
    path = store.save(store.project_dir(pid) / "outputs", name, result["xlsx"])
    prev = db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "output").order_by(EcFile.version.desc()).first()
    now_fig = figures(chapters)
    prev_fig = None
    if prev and prev.note:
        try:
            prev_fig = json.loads(prev.note).get("figures")
        except ValueError:
            prev_fig = None
    note = {"figures": now_fig, "previous": prev_fig, "batch": last_batch.n if last_batch else None,
            "sheets": [c.get("sheet") for c in chapters], "warnings": len(result["warnings"])}
    f = EcFile(project_id=pid, batch_id=last_batch.id if last_batch else None, role="output", rel=name, stored=store.rel_to_root(path),
               size=len(result["xlsx"]), sha256=store.sha256(result["xlsx"]), version=v, note=json.dumps(note))
    db.add(f)
    p.latest_version, p.output_stale = v, False
    p.updated_at = _now()
    if last_batch and not last_batch.output_version:
        last_batch.output_version = v
    st["book"] = details
    with store.state_lock(pid):  # the state as it is now (not as loaded before the build), plus the book details
        now_st = store.load_state(pid)
        now_st["book"] = details
        store.save_state(pid, now_st)
    setup = dict(p.setup or {})
    setup["book"] = details
    p.setup = setup
    run.status, run.finished_at, run.output_version, run.progress, run.message = "done", _now(), v, 1.0, f"v{v} saved"
    run.duration_s = round(time.monotonic() - t0, 1)
    db.commit()
    db.refresh(f)
    return {"filename": name, "version": v, "file_id": f.id, "xlsx_base64": base64.b64encode(result["xlsx"]).decode("ascii"),
            "writes": result["writes"], "warnings": result["warnings"], "sanity": result["sanity"], "grids": result["grids"],
            "castoff": castoff(out, details), "comparison": None, "chapters": out, "figures": now_fig, "previous": prev_fig}


@router.get("/files/{fid}")
def download(fid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    f = db.get(EcFile, fid)
    if not f:
        raise HTTPException(status_code=404, detail="File not found.")
    p = db.query(EcProject).filter(EcProject.id == f.project_id).first()
    if not p or not _visible(p, _access(db, user)) or p.files_purged:
        raise HTTPException(status_code=404, detail="File not found.")
    try:
        path = store.abs_path(f.stored)
    except ValueError:
        raise HTTPException(status_code=404, detail="File not found.")
    if not path.exists():
        raise HTTPException(status_code=404, detail="The stored file is missing.")
    return FileResponse(path, filename=Path(f.rel).name)


# ---- dashboard

def _dash_runs(db: Session, user, days: int, date_from: str, date_to: str, user_id: int | None, client: str,
               project_id: int | None, status: str):
    _expire_stale(db)
    acc = _access(db, user)
    projects = {p.id: p for p in db.query(EcProject).all() if _visible(p, acc)}
    if date_from:
        start = datetime.fromisoformat(date_from)
        end = datetime.fromisoformat(date_to) + timedelta(days=1) if date_to else _now() + timedelta(days=1)
    else:
        today = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        start, end = today - timedelta(days=max(1, days) - 1), today + timedelta(days=1)
    q = db.query(EcRun).filter(EcRun.started_at >= start, EcRun.started_at < end)
    if projects:
        q = q.filter(EcRun.project_id.in_(list(projects)))
    else:
        return [], projects, start, end
    if user_id:
        q = q.filter(EcRun.user_id == user_id)
    if project_id:
        q = q.filter(EcRun.project_id == project_id)
    if status:
        q = q.filter(EcRun.status == status.lower())
    rows = [r for r in q.order_by(EcRun.started_at.desc()).all() if not client or (projects[r.project_id].client or "") == client]
    return rows, projects, start, end


@router.get("/dashboard")
def dashboard(days: int = 30, date_from: str = "", date_to: str = "", user_id: int | None = None, client: str = "",
              project_id: int | None = None, status: str = "", limit: int = 100, offset: int = 0,
              db: Session = Depends(get_db), user=Depends(check_access)):
    rows, projects, start, end = _dash_runs(db, user, days, date_from, date_to, user_id, client, project_id, status)
    reads_done = [r for r in rows if r.kind == "read" and r.status == "done"]
    chs = sum(r.chapters or 0 for r in reads_done)
    secs = sum(r.duration_s or 0 for r in reads_done)
    per_day: dict[str, dict] = {}
    d = start
    while d < end and len(per_day) < 400:
        per_day[d.date().isoformat()] = {"date": d.date().isoformat(), "runs": 0, "chapters": 0, "failed": 0}
        d += timedelta(days=1)
    for r in rows:
        k = r.started_at.date().isoformat()
        if k in per_day:
            per_day[k]["runs"] += 1
            per_day[k]["chapters"] += (r.chapters or 0) if r.kind == "read" and r.status == "done" else 0
            per_day[k]["failed"] += r.status == "failed"
    all_runs = db.query(EcRun.user_id, EcRun.user_name).filter(EcRun.project_id.in_(list(projects) or [-1])).distinct().all()
    return {
        "from": start.date().isoformat(), "to": (end - timedelta(days=1)).date().isoformat(),
        "kpis": {"projects": len({r.project_id for r in rows}), "runs": len(rows), "chapters": chs,
                 "avg_s_per_chapter": round(secs / chs, 1) if chs else None,
                 "running": sum(r.status == "running" for r in rows), "failed": sum(r.status == "failed" for r in rows)},
        "per_day": list(per_day.values()),
        "running": [_run(r, projects[r.project_id]) for r in rows if r.status == "running"],
        "runs": [_run(r, projects[r.project_id]) for r in rows[offset:offset + max(1, min(limit, 500))]],
        "total": len(rows),
        "options": {
            "users": sorted([{"id": u, "name": n or "?"} for u, n in {(u, n) for u, n in all_runs if u}], key=lambda x: x["name"].lower()),
            "clients": sorted({p.client for p in projects.values() if p.client}),
            "projects": sorted([{"id": p.id, "title": f"{p.title}{' ' + p.edition + 'e' if p.edition else ''}"} for p in projects.values() if not p.is_deleted],
                               key=lambda x: x["title"].lower()),
        },
    }


@router.get("/dashboard.xlsx")
def dashboard_xlsx(days: int = 30, date_from: str = "", date_to: str = "", user_id: int | None = None, client: str = "",
                   project_id: int | None = None, status: str = "", db: Session = Depends(get_db), user=Depends(check_access)):
    from openpyxl import Workbook

    rows, projects, start, end = _dash_runs(db, user, days, date_from, date_to, user_id, client, project_id, status)
    wb = Workbook()
    ws = wb.active
    ws.title = "EC Tool runs"
    ws.append(["Project", "Client", "Run", "Batch", "User", "Started (UTC)", "Finished (UTC)", "Duration (s)", "Files", "Chapters",
               "Status", "Output", "Error"])
    batches = {b.id: b.n for b in db.query(EcBatch).filter(EcBatch.project_id.in_(list(projects) or [-1])).all()}
    for r in rows:
        p = projects[r.project_id]
        ws.append([f"{p.title}{' ' + p.edition + 'e' if p.edition else ''}", p.client, "Build output" if r.kind == "build" else "Read batch",
                   batches.get(r.batch_id), r.user_name, r.started_at, r.finished_at, r.duration_s, r.files, r.chapters,
                   r.status, f"v{r.output_version}" if r.output_version else "", r.error or ""])
    for col, w in zip("ABCDEFGHIJKLM", (40, 24, 14, 7, 20, 19, 19, 12, 7, 9, 9, 8, 50)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    name = f"EC_Tool_runs_{start:%d-%b-%y}_to_{end - timedelta(days=1):%d-%b-%y}.xlsx"
    return StreamingResponse(buf, media_type=XLSX_MIME, headers={"Content-Disposition": f'attachment; filename="{name}"'})

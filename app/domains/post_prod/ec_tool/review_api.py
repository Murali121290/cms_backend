"""EC Tool chapter review (31-Dec-2026): the chapter's Word file in OnlyOffice next to the tool's result.

* View / Edit a chapter's Word file in OnlyOffice; Edit is for the project's owner, assignee or an Admin and
  always opens the latest version with track changes on.
* Saving never overwrites: OnlyOffice's save (callback status 2 / 6) stores a new EcFile version
  (role 'edited', version 2, 3 …) next to the received file (version 1), which is never changed.
* Values set and rows added in the review are kept on the chapter ('review_fields', items marked 'review'),
  survive a re-read and later batches (projects.carry_edits).
* Re-read: the chapter's latest file versions are read again and merged, edits kept.
* Updated Word files: the latest edited version of every edited chapter file, one by one or as a ZIP.

OnlyOffice fetches the file and posts its callback without the user's cookie, so those two URLs carry a short
signed token naming the file, the user and whether a save is allowed.
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from jose import jwt
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database import get_db
from app.domains.auth.models import User
from app.integrations.onlyoffice.config import (
    ONLYOFFICE_INTERNAL_URL, ONLYOFFICE_JWT_ENABLED, ONLYOFFICE_PUBLIC_URL, WOPI_BASE_URL)
from app.integrations.onlyoffice.jwt_utils import sign_config, verify_callback_token

from . import store
from .models import EcFile, EcProject
from .projects import carry_edits
from .projects_api import _can_edit, _iso, _now, _project, _uname
from .router import _analyze, check_access
from .grouping import group, merge
from .msp import apply_msp

logger = logging.getLogger("app.post_prod.ec_tool.review")
router = APIRouter(prefix="/ec-tool", tags=["EC Tool review"])

PLUGIN_GUID = "asc.{6E2C1F0A-4B7D-4C1E-9A55-EC7001100001}"  # frontend/public/ec_oo_plugin (selection link)
TOKEN_HOURS = 12
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# what the panel may set on a chapter (cell → key)
FIELDS = {"title": "H2", "author": "H3", "msp": "B6", "refs": "B7", "tables": "B8", "boxes": "B9", "item1_label": "C9",
          "item2": "B10", "item2_label": "C10"}


# ---- tokens for OnlyOffice (no cookie on its requests)

def _secret() -> str:
    return get_settings().SECRET_KEY + ":ec-review"


def _token(fid: int, uid: int, write: bool) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"f": fid, "u": uid, "w": bool(write), "exp": exp}, _secret(), algorithm="HS256")


def _load_user(db: Session, uid):
    return db.get(User, uid)


def _read_token(token: str | None, fid: int) -> dict | None:
    if not token:
        return None
    try:
        data = jwt.decode(token, _secret(), algorithms=["HS256"])
    except Exception:
        return None
    return data if data.get("f") == fid else None


# ---- the chapter's files and their versions

def _chapter(pid: int, pkey: str) -> tuple[dict, dict]:
    st = store.load_state(pid)
    for c in st.get("chapters") or []:
        if c.get("pkey") == pkey:
            return st, c
    raise HTTPException(status_code=404, detail="Chapter not found in this project.")


def _note(f: EcFile) -> dict:
    try:
        return json.loads(f.note) if f.note and f.note.startswith("{") else {}
    except ValueError:
        return {}


def _inputs(db: Session, pid: int, rels: list[str]) -> list[EcFile]:
    """The received file (version 1) behind each of the chapter's files."""
    rows = db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "input", EcFile.rel.in_(rels or [""]),
                                   EcFile.state == "active").order_by(EcFile.id.desc()).all()
    seen, out = set(), []
    for f in rows:
        if f.rel not in seen:
            seen.add(f.rel)
            out.append(f)
    return sorted(out, key=lambda f: rels.index(f.rel) if f.rel in rels else 0)


def _versions(db: Session, src: EcFile) -> list[EcFile]:
    """[version 1 (received), version 2 …] of one chapter file."""
    edits = [f for f in db.query(EcFile).filter(EcFile.project_id == src.project_id, EcFile.role == "edited").all()
             if _note(f).get("src") == src.id]
    return [src] + sorted(edits, key=lambda f: f.version or 0)


def _vj(f: EcFile, n: int) -> dict:
    note = _note(f)
    return {"id": f.id, "version": n, "name": Path(f.rel).name, "by": note.get("by") or "", "at": _iso(f.created_at),
            "size": f.size, "received": f.role == "input"}


def _file_project(db: Session, fid: int, user, edit: bool = False) -> tuple[EcFile, EcProject, EcFile]:
    """(file, project, the received file it is a version of); the user must see the project."""
    f = db.get(EcFile, fid)
    if not f or f.role not in ("input", "edited"):
        raise HTTPException(status_code=404, detail="File not found.")
    p = _project(db, f.project_id, user, edit=edit)
    if p.files_purged:
        raise HTTPException(status_code=404, detail="The project's files were removed.")
    src = f if f.role == "input" else db.get(EcFile, _note(f).get("src") or 0)
    if not src:
        raise HTTPException(status_code=404, detail="File not found.")
    return f, p, src


@router.get("/projects/{pid}/review/{pkey:path}/files")
def review_files(pid: int, pkey: str, db: Session = Depends(get_db), user=Depends(check_access)):
    p = _project(db, pid, user)
    _st, c = _chapter(pid, pkey)
    files = []
    for src in _inputs(db, pid, c.get("files") or []):
        vs = _versions(db, src)
        files.append({"rel": src.rel, "name": Path(src.rel).name, "versions": [_vj(v, i + 1) for i, v in enumerate(vs)],
                      "latest": vs[-1].id})
    return {"files": files, "can_edit": _can_edit(p, user), "reviewed": c.get("reviewed")}


@router.get("/review/files/{fid}/onlyoffice-config")
def onlyoffice_config(fid: int, request: Request, mode: str = "view", db: Session = Depends(get_db), user=Depends(check_access)):
    f, p, src = _file_project(db, fid, user)
    latest = _versions(db, src)[-1]
    write = mode == "edit" and _can_edit(p, user) and f.id == latest.id  # older versions open read-only
    token = _token(f.id, user.id, write)
    origin = request.headers.get("origin") or ""
    if not origin and request.headers.get("referer"):
        u = urlparse(request.headers["referer"])
        origin = f"{u.scheme}://{u.netloc}"
    key = f"ec{f.id}-{(f.sha256 or '')[:16]}" + ("-e" if write else "-v")
    config = {
        "document": {
            "fileType": "docx", "key": key, "title": Path(f.rel).name,
            "url": f"{WOPI_BASE_URL}/api/v2/ec-tool/review/files/{f.id}/content?t={quote(token)}",
            "permissions": {"edit": write, "review": write, "comment": write, "download": True, "print": True},
        },
        "documentType": "word",
        "editorConfig": {
            "mode": "edit" if write else "view",
            "callbackUrl": f"{WOPI_BASE_URL}/api/v2/ec-tool/review/callback/{f.id}?t={quote(token)}",
            "user": {"id": str(user.id), "name": _uname(user)},
            "lang": "en",
            "customization": {
                "autosave": True, "forcesave": True, "chat": False, "comments": True, "compactHeader": True, "help": False,
                "feedback": {"url": ""}, "goback": {"url": ""}, "hideRightMenu": True,
                "review": {"trackChanges": True, "showReviewChanges": False},  # every edit stays visible to the client
            },
            **({"plugins": {"autostart": [PLUGIN_GUID], "pluginsData": [f"{origin}/ec_oo_plugin/config.json"]}} if origin else {}),
        },
    }
    if ONLYOFFICE_JWT_ENABLED:
        config["token"] = sign_config(config)
    return {"config": config, "onlyoffice_public_url": ONLYOFFICE_PUBLIC_URL, "can_edit": write, "key": key,
            "version": _versions(db, src).index(f) + 1, "latest": latest.id}


@router.get("/review/files/{fid}/content")
def file_content(fid: int, t: str = "", db: Session = Depends(get_db)):
    """The file for OnlyOffice (no cookie: the signed token names the file)."""
    if not _read_token(t, fid):
        raise HTTPException(status_code=403, detail="Invalid or expired link.")
    f = db.get(EcFile, fid)
    if not f:
        raise HTTPException(status_code=404, detail="File not found.")
    try:
        path = store.abs_path(f.stored)
    except ValueError:
        raise HTTPException(status_code=404, detail="File not found.")
    if not path.exists():
        raise HTTPException(status_code=404, detail="The stored file is missing.")
    return FileResponse(path, media_type=DOCX_MIME, filename=Path(f.rel).name)


def store_version(db: Session, src: EcFile, data: bytes, user) -> EcFile | None:
    """A new version of a chapter file; None when the bytes are the latest version's (nothing changed)."""
    vs = _versions(db, src)
    sha = store.sha256(data)
    if sha == vs[-1].sha256:
        return None
    n = len(vs) + 1
    name = Path(src.rel).name
    path = store.save(store.project_dir(src.project_id) / "review" / str(src.id), f"v{n}_{name}", data)
    for old in vs[1:]:
        if old.state == "active":
            old.state = "replaced"
    f = EcFile(project_id=src.project_id, batch_id=src.batch_id, role="edited", rel=src.rel, stored=store.rel_to_root(path),
               size=len(data), sha256=sha, version=n, state="active",
               note=json.dumps({"src": src.id, "by": _uname(user), "by_id": getattr(user, "id", None)}))
    db.add(f)
    p = db.get(EcProject, src.project_id)
    if p:
        p.updated_at = _now()
    db.commit()
    db.refresh(f)
    return f


def _download(url: str) -> bytes:
    import requests

    if ONLYOFFICE_PUBLIC_URL and ONLYOFFICE_INTERNAL_URL:
        url = url.replace(ONLYOFFICE_PUBLIC_URL, ONLYOFFICE_INTERNAL_URL, 1)  # the backend cannot reach the public host
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.content


@router.post("/review/callback/{fid}")
async def onlyoffice_callback(fid: int, request: Request, t: str = "", db: Session = Depends(get_db)):
    body = await request.json()
    data = verify_callback_token(dict(request.headers), body)
    if data is None:
        raise HTTPException(status_code=403, detail="Invalid JWT signature in OnlyOffice callback.")
    status = data.get("status")
    if status not in (2, 6):  # 1 editing, 4 closed with no changes, 3 / 7 errors: nothing to store
        return {"error": 0}
    tok = _read_token(t, fid)
    f = db.get(EcFile, fid)
    user = _load_user(db, tok.get("u")) if tok else None
    if not tok or not tok.get("w") or not f or not user:
        logger.warning("EC review save refused for file %s: no write token", fid)
        return {"error": 1}
    p = db.get(EcProject, f.project_id)
    if not p or p.is_deleted or not _can_edit(p, user):
        logger.warning("EC review save refused for file %s (user %s): not the owner / assignee / Admin", fid, user.id)
        return {"error": 1}
    src = f if f.role == "input" else db.get(EcFile, _note(f).get("src") or 0)
    url = data.get("url")
    if not src or not url:
        return {"error": 1}
    try:
        content = await run_in_threadpool(_download, url)
    except Exception as exc:
        logger.error("EC review: could not download the saved file %s: %s", fid, exc)
        return {"error": 1}
    store_version(db, src, content, user)
    return {"error": 0}


class SaveIn(BaseModel):
    key: str


@router.post("/review/files/{fid}/save")
def force_save(fid: int, body: SaveIn, db: Session = Depends(get_db), user=Depends(check_access)):
    """'Save as new version': ask OnlyOffice to send the open document now (its callback stores the version)."""
    import requests

    _f, p, _src = _file_project(db, fid, user, edit=True)
    if not body.key.startswith(f"ec{fid}-"):
        raise HTTPException(status_code=400, detail="That editor session is not for this file.")
    cmd = {"c": "forcesave", "key": body.key}
    payload = {**cmd, "token": sign_config(cmd)} if ONLYOFFICE_JWT_ENABLED else cmd
    try:
        r = requests.post(f"{ONLYOFFICE_INTERNAL_URL}/coauthoring/CommandService.ashx", json=payload, timeout=20)
        err = r.json().get("error", 1)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OnlyOffice did not answer: {exc}")
    # 4 = no changes since the last save
    if err not in (0, 4):
        raise HTTPException(status_code=502, detail=f"OnlyOffice could not save (error {err}).")
    return {"requested": True, "no_changes": err == 4}


# ---- the chapter's values

class ReviewIn(BaseModel):
    set: dict = {}  # {title|author|msp|refs|tables|boxes|item1_label|item2|item2_label: value}
    add_art: dict | None = None  # {kind, num, parts, legend, note}
    add_perm: dict | None = None  # {type, num, credit, cap, replace?}: replace=True changes the existing row of that type and number
    include_perm: dict | None = None  # {idx, type, num, include}: remove a row the tool read from the log (or bring it back)
    edit_perm: dict | None = None  # {idx, type, num, cap, credit, new_type?, new_num?}: caption / credit split as in the manuscript
    remove_review: dict | None = None  # {"art": label} | {"perm": [type, num]}: take back an item added in review
    remove_art: dict | None = None  # {kind, label, remove}: an art row the tool read that is not in the log (or bring it back)
    reviewed: bool | None = None


# 1-Jan-2027: anything the tool did not find can be added by hand, so the reviewed log is complete
PERM_TYPES = ("Figure", "Table", "Box", "Photo")
ART_PERM_KINDS = ("UnFig", "Visual abstract", "Algorithm", "Diagram", "Animation", "Video")  # written 'Figure' + 'UnFig 1.1'
UNNUM_KINDS = {"Unnumbered table": ("Table", "Unnum table"), "Unnumbered box": ("Box", "Unnum box")}
NUM_RX = r"\d+(?:\s*[.\-–]\s*\d+){1,2}[A-Za-z]?"  # 1.3 · 2.2-1 · 1.1.1


def perm_key(c: dict, kind: str, num: str) -> tuple[str, str]:
    """(type, number) written to the Permissions Log for a row added in review; a blank number on an unnumbered kind takes the next one."""
    chap = str(c.get("id") or c.get("n") or "")
    if kind in UNNUM_KINDS or kind == "UnFig" and not num:
        t, word = UNNUM_KINDS.get(kind, ("Figure", "UnFig"))
        if not num:
            used = [p for p in c.get("perms") or [] if str(p.get("num") or "").startswith(word)]
            num = f"{chap}.{len(used) + 1}" if chap else str(len(used) + 1)
        return t, f"{word} {num}"
    if kind in ART_PERM_KINDS:
        return "Figure", f"{kind} {num}"
    if kind == "Other":
        return "Other feature", num
    return kind, num


def _same_num(a, b) -> bool:
    n = lambda v: re.sub(r"[\s\-–]", ".", str(v or "")).lower()
    return n(a) == n(b)


def _mark(user) -> dict:
    return {"by": _uname(user), "at": _iso(_now())}


@router.patch("/projects/{pid}/review/{pkey:path}")
def review_chapter(pid: int, pkey: str, body: ReviewIn, db: Session = Depends(get_db), user=Depends(check_access)):
    """Set a value, add a row from the selected text, or tick 'reviewed' — kept through re-reads and later batches."""
    p = _project(db, pid, user, edit=True)
    with store.state_lock(pid):
        st, c = _chapter(pid, pkey)
        for k, v in (body.set or {}).items():
            if k not in FIELDS:
                raise HTTPException(status_code=400, detail=f"'{k}' cannot be set here.")
            c[k] = v
            c.setdefault("review_fields", {})[k] = v
            c.setdefault("ev", {})[FIELDS[k]] = {"rule": f"set in chapter review by {_uname(user)}", "text": str(v)[:200]}
        if body.add_art:
            a = body.add_art
            kind = (a.get("kind") or "Figure").strip()
            num = re.sub(r"\s+", "", str(a.get("num") or ""))
            if not num and kind == "UnFig":  # unnumbered figure: the next one of the chapter (1.3 → UnFig 1.3; section 1.2 → 1.2.1)
                chap = str(c.get("id") or c.get("n") or "")
                k = len([x for x in c.get("art") or [] if x.get("kind") == "UnFig"]) + 1
                num = f"{chap}.{k}" if chap else str(k)
            if not num:
                raise HTTPException(status_code=400, detail="A number is needed for the art row.")
            parts = (a.get("parts") or "").strip()
            label = f"{num} {parts}".strip() if kind == "Figure" else num
            if any((x.get("kind") or "Figure") == kind and x.get("label") == label for x in c.get("art") or []):
                raise HTTPException(status_code=409, detail=f"{kind} {label} is already in the art log.")
            c.setdefault("art", []).append({"kind": kind, "num": num, "label": label, "parts": parts, "type": a.get("type") or "",
                                            "note": a.get("note") or "Added in review", "legend": (a.get("legend") or "")[:300],
                                            "review": _mark(user)})
            if kind == "Figure":
                c.setdefault("figs", []).append(num)
        if body.add_perm:
            x = body.add_perm
            kind = (x.get("type") or "Figure").strip()
            unnum = kind in UNNUM_KINDS or kind == "UnFig"
            if not (x.get("credit") or "").strip() or (not x.get("num") and not unnum):
                raise HTTPException(status_code=400, detail="A number and the credit text are needed for a permission row.")
            if kind == "Other":
                ptype, pnum = perm_key(c, kind, str(x["num"]).strip()[:60])
            else:
                # 'Figure 1.3' in the number: the word is the type, only '1.3' is the number (never 'Table Figure 1.3')
                mm = re.match(rf"(?i)^\s*(fig(?:ure)?\.?|table|box|photo)?\s*({NUM_RX})?\s*$", str(x.get("num") or ""))
                if not mm or (not mm.group(2) and not unnum):
                    raise HTTPException(status_code=400, detail="The number should look like 1.3, 2.2-1 or 1.1.1 (or 'Figure 1.3').")
                word = (mm.group(1) or "").lower()
                if word:
                    kind = "Figure" if word.startswith("fig") else word.capitalize()
                if kind not in PERM_TYPES + ART_PERM_KINDS + tuple(UNNUM_KINDS):
                    kind = "Figure"
                ptype, pnum = perm_key(c, kind, re.sub(r"\s+", "", mm.group(2) or ""))
            same = [r for r in c.get("perms") or [] if r.get("type") == ptype and _same_num(r.get("num"), pnum)]
            if x.get("replace") and same:
                # 'Figure 1.11 already exists — replace?' yes: the existing row takes the new caption and credit (no second row)
                r = next((r for r in same if r.get("include")), same[0])
                r.update({"cap": (x.get("cap") or "")[:300], "credit": x["credit"].strip(), "include": True,
                          "edited": {**_mark(user), "cap": (x.get("cap") or "")[:300], "credit": x["credit"].strip()}})
            else:
                c.setdefault("perms", []).append({"type": ptype, "num": pnum, "cap": (x.get("cap") or "")[:300],
                                                  "credit": x["credit"].strip(), "cls": "", "likely": "Check", "src": "Added in review",
                                                  "include": True, "review": _mark(user)})
        if body.include_perm:
            x = body.include_perm
            perms = c.get("perms") or []
            i = x.get("idx")
            if not isinstance(i, int) or not 0 <= i < len(perms) or perms[i].get("type") != x.get("type") or not _same_num(perms[i].get("num"), x.get("num")):
                raise HTTPException(status_code=409, detail="This permission row changed — reload the chapter.")
            perms[i]["include"] = bool(x.get("include"))  # carry_edits keeps 'include' through re-reads
        if body.edit_perm:
            x = body.edit_perm
            perms = c.get("perms") or []
            i = x.get("idx")
            if not isinstance(i, int) or not 0 <= i < len(perms) or perms[i].get("type") != x.get("type") or not _same_num(perms[i].get("num"), x.get("num")):
                raise HTTPException(status_code=409, detail="This permission row changed — reload the chapter.")
            if not (x.get("credit") or "").strip():
                raise HTTPException(status_code=400, detail="The credit line cannot be empty.")
            r = perms[i]
            if r.get("review"):  # a row added in review: change it in place
                r["cap"], r["credit"] = (x.get("cap") or "").strip()[:300], x["credit"].strip()
                nt, nn = x.get("new_type"), re.sub(r"\s+", "", str(x.get("new_num") or ""))
                if nt in PERM_TYPES:
                    r["type"] = nt
                if re.fullmatch(NUM_RX, nn):
                    r["num"] = nn
            else:  # a row the tool read: keep its key, remember the hand split so a re-read keeps it
                r["cap"], r["credit"] = (x.get("cap") or "").strip()[:300], x["credit"].strip()
                r["edited"] = {**_mark(user), "cap": r["cap"], "credit": r["credit"]}
        if body.remove_review:
            if "art" in body.remove_review:
                c["art"] = [a for a in c.get("art") or [] if not (a.get("review") and a.get("label") == body.remove_review["art"])]
            if "perm" in body.remove_review:
                t_, n_ = body.remove_review["perm"]
                c["perms"] = [x for x in c.get("perms") or [] if not (x.get("review") and x.get("type") == t_ and str(x.get("num")) == str(n_))]
        if body.remove_art:
            # an art row the tool read that is not really in the log: kept aside (not written), 'undo' brings it back
            x = body.remove_art
            src, dst = ("art", "art_removed") if x.get("remove", True) else ("art_removed", "art")
            rows = c.get(src) or []
            k = next((i for i, a in enumerate(rows) if (a.get("kind") or "Figure") == (x.get("kind") or "Figure") and a.get("label") == x.get("label")), None)
            if k is None:
                raise HTTPException(status_code=409, detail="This art row changed — reload the chapter.")
            row = rows.pop(k)
            row["removed"] = _mark(user) if dst == "art_removed" else None
            c.setdefault(dst, []).append(row)
            c[src] = rows
        if body.reviewed is not None:
            c["reviewed"] = _mark(user) if body.reviewed else None
        c["rrev"] = int(c.get("rrev") or 0) + 1  # an older copy of this chapter (the workbench's auto-save) cannot overwrite it
        store.save_state(pid, st)
    if p.latest_version:
        p.output_stale = True
    p.updated_at = _now()
    db.commit()
    return {"chapter": c, "output_stale": p.output_stale}


@router.post("/projects/{pid}/review/{pkey:path}/reread")
async def reread_chapter(pid: int, pkey: str, db: Session = Depends(get_db), user=Depends(check_access)):
    """Read the chapter's latest file versions again (same reading as a batch); edits and review additions are kept."""
    p = _project(db, pid, user, edit=True)
    st, old = _chapter(pid, pkey)
    setup = p.setup or {}
    docs = []
    for src in _inputs(db, pid, old.get("files") or []):
        latest = _versions(db, src)[-1]
        docs.append((src.rel, store.abs_path(latest.stored).read_bytes()))
    if not docs:
        raise HTTPException(status_code=404, detail="The chapter's Word files are not stored in the project.")
    layout = (setup.get("msp") or {}).get("method") == "layout"
    fresh_files = await run_in_threadpool(_analyze, docs, False, [], layout)
    with store.state_lock(pid):
        st, old = _chapter(pid, pkey)  # the state as it is now: the reading above took a while
        by_rel = {f["rel"]: f for f in fresh_files}
        files = []
        for f in st.get("files") or []:
            r = f.get("rel") or f.get("file")
            if r in by_rel:
                nf = {**by_rel[r], "batch": f.get("batch")}
                for k in ("rel",):
                    nf[k] = r
                files.append(nf)
            else:
                files.append(f)
        g = group(files, setup.get("structure") or None, st.get("overrides") or {})
        fresh = merge(files, g, setup.get("naming") or "id_title")
        apply_msp(fresh, setup.get("msp") or {})
        rows = {r["rel"]: r for r in g["rows"]}
        olds = {c.get("pkey"): c for c in st.get("chapters") or []}
        out, now_c = [], None
        for c in fresh:
            c["pkey"] = rows[c["files"][0]]["key"]
            o = olds.get(c["pkey"])
            if c["pkey"] == pkey and o:
                ch, _lost = carry_edits(o, c)
                for k in ("batch", "batches", "origin"):
                    ch[k] = o.get(k)
                ch["reread"] = _mark(user)
                now_c = ch
                out.append(ch)
            elif o:
                out.append(o)  # other chapters are not touched
            else:
                out.append(c)
        st.update({"files": files, "chapters": out, "grouping": g})
        store.save_state(pid, st)
    if p.latest_version:
        p.output_stale = True
    p.updated_at = _now()
    db.commit()
    return {"chapter": now_c}


# ---- updated Word files (delivery)

def _edited(db: Session, pid: int) -> list[tuple[EcFile, EcFile, int]]:
    """[(received file, latest edited version, version number)] for every chapter file edited in review."""
    out = []
    for src in db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "input", EcFile.state == "active").all():
        vs = _versions(db, src)
        if len(vs) > 1:
            out.append((src, vs[-1], len(vs)))
    return sorted(out, key=lambda x: x[0].rel.lower())


@router.get("/projects/{pid}/edited-files")
def edited_files(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    _project(db, pid, user)
    return {"files": [{"rel": s.rel, "name": Path(s.rel).name, "file_id": v.id, "version": n, "by": _note(v).get("by") or "",
                       "at": _iso(v.created_at)} for s, v, n in _edited(db, pid)]}


@router.get("/projects/{pid}/edited-files.zip")
def edited_files_zip(pid: int, db: Session = Depends(get_db), user=Depends(check_access)):
    """The latest version of every edited chapter file, under the names they were received with (tracked changes kept)."""
    p = _project(db, pid, user)
    rows = _edited(db, pid)
    if not rows:
        raise HTTPException(status_code=404, detail="No chapter file was edited in review.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for src, v, _n in rows:
            z.write(store.abs_path(v.stored), store.safe_rel(src.rel))
    buf.seek(0)
    name = re.sub(r"[^\w.\- ]+", "_", f"{p.title} - edited Word files.zip")
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

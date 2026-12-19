"""Create stages + a workflow from a client's stage sheet (Stage · Owner · TAT), e.g. Springer_Workflow stages.xlsx.

Every row becomes a NEW stage named "<prefix><sheet name>" (default "SPC-"), so the stages live projects already use
are never changed. The row order becomes the client's workflow. Two steps:
  preview(...)  reads the file and proposes each row (nothing saved);
  apply(...)    saves exactly the rows the user confirmed, in one transaction.
Re-importing updates the same prefixed stages (never duplicates).
"""
from __future__ import annotations

import csv
import difflib
import io
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.workflow.access import PROJECT_PM_OWNER, client_code_key
from app.domains.workflow.models import StageMaster, WorkflowMaster
from app.services import tat

# Looked up by its exact name in the MA-first flow (access.py, api_v1.send_ma_*, ma_intake) — never prefixed.
SHARED_STAGES = {"manuscript analysis": "Manuscript Analysis"}
PM_ROLES = ["Project Manager", "Senior Project Manager"]
PM_OWNER_WORDS = {"pm", "project manager", "projectmanager", "project's pm"}
EXAMPLE_CHAPTER = {"pages": 78, "proof_pages": 96, "counts": {"redraws": 12, "conversions": 30}}
MAX_STAGE_NAME = 100

# No same-name stage: borrow the team roles of the stage doing that kind of work
KEYWORD_STAGES = [
    (r"proof\s*read|editorial proof", "Proofreading"),
    (r"typeset", "Typesetting"),
    (r"\bindex", "Indexing"),
    (r"mechanical|ce review by internal|copyedit|language", "Language Editing"),
    (r"castoff|manuscript", "Manuscript Analysis"),
    (r"design", "Design clean-up"),
    (r"\bart\b|redraw|illustr", "Art Processing"),
    (r"xml", "XML Conversion"),
    (r"typeset|comp\b|corr|proofs|rptr|printer|archive|final", "Typesetting"),
]


class ImportError_(ValueError):
    pass


def _as_list(v: Any) -> list:
    """ARRAY/JSON columns: a list in Postgres, JSON text in the SQLite test database."""
    if isinstance(v, str):
        import json
        try:
            v = json.loads(v)
        except ValueError:
            return [v] if v else []
    return list(v or [])


# ── reading the file ─────────────────────────────────────────────────────────────────────────

def _header_index(cells: list[Any]) -> Optional[dict[str, int]]:
    idx: dict[str, int] = {}
    for i, c in enumerate(cells):
        t = re.sub(r"\s+", " ", str(c or "")).strip().lower()
        if not t:
            continue
        if "stage" not in idx and re.fullmatch(r"stages?( name)?", t):
            idx["stage"] = i
        elif "owner" not in idx and "owner" in t:
            idx["owner"] = i
        elif "tat" not in idx and (re.search(r"\btat\b", t) or "turnaround" in t):
            idx["tat"] = i
        elif "group" not in idx and "group" in t and "mail" not in t:
            idx["group"] = i  # optional "Stage Group" column (planning-page rows)
    return idx if {"stage", "owner", "tat"} <= idx.keys() else None


def read_rows(filename: str, content: bytes, sheet: Optional[str] = None) -> tuple[str, list[dict]]:
    """(sheet name, [{row, stage, owner, tat}]) from the chosen sheet, else the first sheet that has the 3
    headed columns."""
    return _pick_sheet(list_sheets(filename, content), sheet)


def _pick_sheet(found: list[tuple[str, list[dict]]], sheet: Optional[str]) -> tuple[str, list[dict]]:
    if not found:
        raise ImportError_("No sheet has the columns Stages · Stage owners · TAT for each stage.")
    want = (sheet or "").strip().lower()
    if want:
        for title, rows in found:
            if title.strip().lower() == want:
                return title, rows
        raise ImportError_(f"Sheet “{sheet}” has no Stages · Stage owners · TAT columns.")
    return found[0]


def sheet_list(found: list[tuple[str, list[dict]]]) -> list[dict]:
    return [{"title": t, "rows": len(rows)} for t, rows in found]


def list_sheets(filename: str, content: bytes) -> list[tuple[str, list[dict]]]:
    """Every sheet that has the 3 headed columns and at least one stage row, in workbook order."""
    name = (filename or "").lower()
    sheets: list[tuple[str, list[list[Any]]]] = []
    if name.endswith(".csv"):
        text = content.decode("utf-8-sig", errors="replace")
        sheets.append(("CSV", [r for r in csv.reader(io.StringIO(text))]))
    elif name.endswith((".xlsx", ".xlsm")):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        except Exception as e:  # noqa: BLE001
            raise ImportError_(f"Could not open the Excel file: {e}")
        for ws in wb.worksheets:
            sheets.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
    else:
        raise ImportError_("Upload an .xlsx or .csv file.")
    found: list[tuple[str, list[dict]]] = []
    for title, rows in sheets:
        for h, cells in enumerate(rows[:20]):
            idx = _header_index(cells)
            if not idx:
                continue
            out = []
            for n, r in enumerate(rows[h + 1:], start=h + 2):
                get = lambda k: r[idx[k]] if k in idx and idx[k] < len(r) else None  # noqa: E731
                stage = re.sub(r"\s+", " ", str(get("stage") or "")).strip()
                if not stage:
                    continue
                tat_cell = get("tat")
                out.append({"row": n, "stage": stage, "owner": str(get("owner") or "").strip(),
                            "tat": tat_cell if isinstance(tat_cell, (int, float)) else str(tat_cell or "").strip(),
                            "group": re.sub(r"\s+", " ", str(get("group") or "")).strip()[:100]})
            if out:
                found.append((title, out))
                break
    return found


# ── owners and roles ─────────────────────────────────────────────────────────────────────────

def _full_name(u: User) -> str:
    fn, ln = (u.first_name or "").strip(), (u.last_name or "").strip()
    if fn and ln and not fn.lower().endswith(ln.lower()):
        return f"{fn} {ln}"
    return fn or ln or u.username


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def resolve_owner(owner: str, users: list[User], client_names: Optional[list[str]] = None) -> dict:
    """{username, label, role, flags[], candidates[]} for the sheet's Owner text."""
    text = (owner or "").strip()
    key = text.lower()
    if not text:
        return {"username": None, "label": "", "role": None, "flags": ["No owner in the sheet — pick one"], "candidates": []}
    if key in PM_OWNER_WORDS:
        return {"username": PROJECT_PM_OWNER, "label": "Project's PM", "role": "Project Manager", "flags": [],
                "note": "per project, like Job Initiation", "candidates": []}
    want = _norm(text)
    hits = [u for u in users if want and (want in _norm(_full_name(u)) or want == _norm(u.username)
                                          or _norm(u.first_name).startswith(want))]
    starts = [u for u in hits if _norm(_full_name(u)).startswith(want) or _norm(u.username).startswith(want)]
    if starts:  # "Sangeetha" means Sangeetha A, not Umasangeetha P
        hits = starts
    if not hits:  # typos such as "Mahalaskmi"
        names = {_norm(u.first_name or u.username): u for u in users}
        close = difflib.get_close_matches(want, list(names), n=3, cutoff=0.8)
        hits = [names[c] for c in close]
    if not hits:
        if any(want and want in _norm(c) for c in (client_names or [])):
            # a client step (e.g. "rPTR review by Springer") is followed up by the project's PM
            return {"username": PROJECT_PM_OWNER, "label": "Project's PM", "role": "Project Manager",
                    "flags": [f"“{text}” is the client — the project's PM owns this step"], "candidates": []}
        return {"username": None, "label": "", "role": None,
                "flags": [f"No active user named “{text}” — pick the owner"], "candidates": []}
    hits.sort(key=lambda u: (not (u.role or "").strip(), _full_name(u)))
    pick = hits[0]
    flags = []
    if len(hits) > 1:
        flags.append(f"{len(hits)} users match “{text}” — picked {_full_name(pick)}")
    role = (pick.role or "").strip() or None
    if not role:
        flags.append(f"{_full_name(pick)} has no Role in User Management")
    elif role.lower() == "admin":
        flags.append("Owner's role is Admin — team roles added from the closest stage")
    return {"username": pick.username, "label": _full_name(pick), "role": role, "flags": flags,
            "candidates": [{"username": u.username, "label": _full_name(u), "role": u.role} for u in hits[:5]]}


def _stage_by_name(stages: dict[str, StageMaster], name: str) -> Optional[StageMaster]:
    k = _norm(name)
    if k in stages:
        return stages[k]
    close = difflib.get_close_matches(k, list(stages), n=1, cutoff=0.92)
    return stages[close[0]] if close else None


def suggest_roles(sheet_name: str, owner: dict, stages: dict[str, StageMaster]) -> tuple[list[str], Optional[StageMaster]]:
    """Owner's Role (+ PM roles for the project's PM) + roles of the same-name stage, else the closest kind of stage."""
    src = _stage_by_name(stages, sheet_name)
    if src is None and owner.get("username") != PROJECT_PM_OWNER:
        low = sheet_name.lower()
        for pat, name in KEYWORD_STAGES:
            if re.search(pat, low):
                src = stages.get(_norm(name))
                break
    roles: list[str] = []
    if owner.get("username") == PROJECT_PM_OWNER:
        roles += PM_ROLES
    elif owner.get("role") and owner["role"].lower() != "admin":
        roles.append(owner["role"])
    if src is not None:
        roles += [r for r in _as_list(src.roles) if r and str(r).lower() != "admin"]
    seen, out = set(), []
    for r in roles:
        if r.lower() not in seen:
            seen.add(r.lower())
            out.append(r)
    return out, src


# ── preview / apply ──────────────────────────────────────────────────────────────────────────

# Spelling slips in client sheets, fixed in the stage name only (the sheet text is still shown).
NAME_FIXES = {"assessement": "assessment"}


def fix_name(name: str) -> str:
    out = name
    for wrong, right in NAME_FIXES.items():
        out = re.sub(wrong, lambda m, r=right: r.capitalize() if m.group(0)[0].isupper() else r, out,
                     flags=re.IGNORECASE)
    return out


def _prefixed(prefix: str, name: str) -> str:
    return f"{prefix}{fix_name(name)}"[:MAX_STAGE_NAME]


def _same_rule(a: Optional[dict], b: Optional[dict]) -> bool:
    try:
        return tat.normalize_rule(a) == tat.normalize_rule(b)
    except ValueError:
        return False


def _is_reusable(st: StageMaster, owner_username: Optional[str], rule: Optional[dict]) -> bool:
    """The existing prefixed stage already has this owner and TAT: use it as it is (roles untouched)."""
    return bool(owner_username) and (st.owner_username or "") == owner_username and rule is not None \
        and _same_rule(tat.effective_rule(st), rule)


def preview(db: Session, filename: str, content: bytes, prefix: str = "SPC-", workflow_name: str = "",
            client_code: str = "", sheet: str = "") -> dict:
    found = list_sheets(filename, content)
    sheet, raw = _pick_sheet(found, sheet)
    from app.domains.clients.models import Client
    users = db.query(User).filter(User.active_status == True).all()  # noqa: E712
    client_names = [n for (n,) in db.query(Client.company).all() if n]
    all_stages = db.query(StageMaster).all()
    stages = {_norm(s.stage_name): s for s in all_stages if not s.stage_name.startswith(prefix)} if prefix else \
        {_norm(s.stage_name): s for s in all_stages}
    by_exact = {s.stage_name.lower(): s for s in all_stages}
    seen: dict[str, int] = {}
    rows = []
    for r in raw:
        name = r["stage"]
        shared = SHARED_STAGES.get(name.lower())
        rule = tat.parse_tat_text(r["tat"])
        owner = resolve_owner(r["owner"], users, client_names)
        roles, src = suggest_roles(name, owner, stages)
        stage_name = shared or _prefixed(prefix, name)
        key = fix_name(name).lower()
        if key in seen:
            action = "duplicate"
        elif shared:
            action = "shared"
        elif stage_name.lower() in by_exact:
            # existing stages are never changed by an import: the row uses the stage as it is
            action = "reuse"
            if not _is_reusable(by_exact[stage_name.lower()], owner.get("username"), rule):
                owner = {**owner, "flags": [*owner.get("flags", []),
                                            f"{stage_name} already exists with a different owner or TAT — "
                                            "it is used as it is (edit it in Stage Management)"]}
        else:
            action = "create"
        seen.setdefault(key, r["row"])
        ex = tat.stage_days(rule, 0, EXAMPLE_CHAPTER) if rule else (None, "", False)
        rows.append({
            "row": r["row"], "sheet_name": name, "stage_name": stage_name, "action": action,
            "duplicate_of": seen[key] if action == "duplicate" else None,
            "name_fixed": fix_name(name) != name,
            "owner_text": r["owner"], "owner_username": owner.get("username"), "owner_label": owner.get("label"),
            "owner_role": owner.get("role"), "owner_note": owner.get("note"), "owner_flags": owner.get("flags", []),
            "owner_candidates": owner.get("candidates", []),
            "tat_text": str(r["tat"]), "rule": rule, "tat_summary": tat.tat_summary(rule),
            "kind_label": tat.KIND_LABELS.get(rule["kind"]) if rule else None,
            "example_days": ex[0], "example_how": ex[1],
            "roles": roles if action in ("create", "update") else [],
            "roles_from": src.stage_name if src is not None else None,
            "same_name_stage": bool(src is not None and _norm(src.stage_name) == _norm(name)),
            "in_workflow": action != "duplicate",
            "stage_group": r.get("group") or None,
            # group the existing stage already has in Stage Master (reuse / shared rows keep it; the workflow overrides it)
            "current_group": (by_exact[stage_name.lower()].stage_group if stage_name.lower() in by_exact else None),
        })
    counts = {k: sum(1 for x in rows if x["action"] == k) for k in ("create", "update", "reuse", "shared", "duplicate")}
    existing_wf = bool(workflow_name) and db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == workflow_name).first() is not None
    return {"sheet": sheet, "sheets": sheet_list(found), "prefix": prefix, "workflow_name": workflow_name, "client_code": client_code,
            "workflow_exists": existing_wf, "rows": rows, "counts": counts}


def owner_role(owner_username: Optional[str], user_role: Optional[str], roles: list[str]) -> Optional[str]:
    """Stage Management "Owner role": Project Manager for the project's PM, else the owner's Role (not Admin),
    else the first team role of the stage."""
    if owner_username == PROJECT_PM_OWNER:
        return "Project Manager"
    if user_role and user_role.lower() != "admin":
        return user_role
    return next((r for r in roles if r and r.lower() != "admin"), None)


def _group(r: dict) -> Optional[str]:
    g = re.sub(r"\s+", " ", str(r.get("stage_group") or "")).strip()[:100]
    return g or None


def apply(db: Session, payload: dict) -> dict:
    """payload: {prefix, workflow_name, client_code, replace_workflow, rows:[{sheet_name, stage_name, action,
    owner_username, rule, roles, in_workflow}]}. Never touches a stage that is not prefixed (except reading
    the shared Manuscript Analysis stage for the workflow chain)."""
    prefix = str(payload.get("prefix") or "").strip()
    if not prefix:
        raise ImportError_("A stage name prefix is required (e.g. SPC-) so existing stages are never changed.")
    wf_name = str(payload.get("workflow_name") or "").strip()
    client = str(payload.get("client_code") or "").strip()
    rows = payload.get("rows") or []
    user_roles = {u.username: (u.role or "").strip() for u in
                  db.query(User.username, User.role).filter(User.active_status == True).all()}  # noqa: E712
    users = set(user_roles)
    existing = {s.stage_name.lower(): s for s in db.query(StageMaster).all()}
    sources = {_norm(s.stage_name): s for s in existing.values() if not s.stage_name.startswith(prefix)}

    created, updated, reused, chain, errors = [], [], [], [], []
    for r in rows:
        action = r.get("action")
        if action in ("skip", "duplicate"):
            continue
        name_key = _prefixed(prefix, str(r.get("sheet_name") or "").strip()).lower()
        if action in ("create", "update") and name_key in existing:
            action = "reuse"  # never change an existing stage
        if action == "reuse":
            # existing stage with the same owner + TAT: only placed in the workflow, never changed
            st = existing.get(_prefixed(prefix, str(r.get("sheet_name") or "").strip()).lower())
            if st is None:
                errors.append(f"{r.get('stage_name')}: stage to reuse not found")
            elif r.get("in_workflow", True):
                chain.append((st.stage_name, _group(r)))
                reused.append(st.stage_name)
            continue
        if action == "shared":
            st = existing.get(str(r.get("stage_name") or "").lower())
            if st is None:
                errors.append(f"{r.get('stage_name')}: shared stage not found")
            elif r.get("in_workflow", True):
                chain.append((st.stage_name, _group(r)))
            continue
        name = _prefixed(prefix, str(r.get("sheet_name") or "").strip())
        if not r.get("sheet_name"):
            continue
        try:
            rule = tat.normalize_rule(r.get("rule"))
        except ValueError as e:
            errors.append(f"{name}: TAT — {e}")
            continue
        if not rule:
            errors.append(f"{name}: enter the TAT")
            continue
        owner = r.get("owner_username")
        if owner and owner != PROJECT_PM_OWNER and owner not in users:
            errors.append(f"{name}: owner '{owner}' is not an active user")
            continue
        if not owner:
            errors.append(f"{name}: pick an owner")
            continue
        roles = [x for x in dict.fromkeys(str(x).strip() for x in (r.get("roles") or [])) if x]
        st = existing.get(name.lower())
        if st is None:
            src = _stage_by_name(sources, r["sheet_name"])
            st = StageMaster(stage_name=name, description=f"Imported for {client or 'client'} from the stage sheet",
                             client_owners={}, handback_checklist=_as_list(src.handback_checklist) if src else [],
                             processing_actions=_as_list(src.processing_actions) if src else [],
                             direct_move=True, owner_designation=None)
            st.stage_group = _group(r)
            db.add(st)
            existing[name.lower()] = st
            created.append(name)
        else:
            updated.append(name)
        st.tat_rule = rule
        st.client_tat = {}
        tat.sync_legacy_fields(st, rule)
        st.owner_username = owner
        st.owner_designation = owner_role(owner, user_roles.get(owner), roles)
        st.direct_move = True  # imported stages: the owner moves chapters on (no assign / hand back / QA)
        st.roles = roles
        st.active_status = bool(roles)
        if r.get("in_workflow", True):
            chain.append((name, _group(r)))
    if errors:
        db.rollback()
        raise ImportError_("; ".join(errors[:8]) + (f" (+{len(errors) - 8} more)" if len(errors) > 8 else ""))

    wf_rows = 0
    if wf_name and chain:
        # existing workflows are never changed by an import
        if db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == wf_name).first() is not None:
            db.rollback()
            raise ImportError_(f"A workflow named “{wf_name}” already exists — use another workflow name.")
        codes = [client] if client else []
        names = [n for n, _ in chain]
        for i, (s, group) in enumerate(chain):
            master = existing.get(s.lower())
            # the sheet's group is kept on the workflow only where it differs from the stage's Stage Master group
            override = group if group and group != (getattr(master, "stage_group", None) or None) else None
            db.add(WorkflowMaster(workflow_name=wf_name, stage_name=s,
                                  previous_stage=names[i - 1] if i > 0 else None,
                                  next_stage=names[i + 1] if i + 1 < len(names) else None,
                                  description=f"Created from the {client or 'client'} stage sheet",
                                  division_codes=codes, active_status=True, stage_group=override))
            wf_rows += 1
    db.commit()
    return {"created": created, "updated": updated, "reused": reused, "workflow_name": wf_name if wf_rows else None,
            "workflow_stages": wf_rows, "inactive": [n for n in created + updated if not _as_list(existing[n.lower()].roles)],
            "existing_changed": 0}


def client_code_canonical(db: Session, code: str) -> Optional[str]:
    from app.domains.clients.models import Client
    want = client_code_key(code)
    for (division,) in db.query(Client.division).filter(Client.division.isnot(None)).all():
        if client_code_key(division) == want:
            return division.strip()
    return None

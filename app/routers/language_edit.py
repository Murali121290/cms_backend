"""
API router for Ninja Inkflow Language Editing.
Provides endpoints for rule management (CE support JSON sync), job execution, finding reviews, and redlined DOCX export.
"""
import datetime
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional
from fastapi import APIRouter, Depends, HTTPException, Body
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.database import get_db
from app.domains.auth.security import get_current_user_from_cookie, get_user_full_name
from app.domains.processing.language_edit_models import LanguageEditJob, LanguageEditFinding
from app.domains.workflow import access as wf_access
from app.domains.processing.service import check_permission
from app.models import User

from app.processing.language_editing import (
    abbreviations,
    abbreviations_metadata,
    ambiguous_scan,
    basic_grammar,
    custom_dict,
    docx_io,
    engine,
    finding_sanitizer,
    genus_species,
    project_specific,
    segmenter,
    spell_check,
)
from app.processing.language_editing.rules import load_rules_from_dict, load_house_style_from_dict
from app.services.language_rule_service import (
    DEFAULT_DASH_PROFILE,
    get_available_style_profiles,
    get_project_language_rules,
    get_project_language_rules_history,
    save_project_language_rules,
    add_project_custom_rule,
    delete_project_custom_rule,
)

# Roles permitted to edit (not just view) the per-project rule selection.
RULES_EDIT_ROLES = {
    "admin",
    "projectmanager",
    "project manager",
    "editorial manager",
    "editorialmanager",
    "team lead - language editing",
    "team lead language editing",
    "team leader - language editing",
    "team leader language editing",
    "team lead - editorial",
    "technical editor",
    "technicaleditor",
}

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["Language Editing"])


def _require_language_user(user: Optional[User]) -> User:
    """Require an authenticated user with Language Editing permission.

    Raises 401 if the request has no valid session cookie, 403 if the user's
    roles don't include any member of PROCESS_PERMISSIONS["language"].
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    check_permission(user, "language", logger=logger)
    return user


def _require_rules_editor(user: Optional[User]) -> User:
    """Require Admin or Project Manager to edit the per-project rule selection.

    Language Editors can read rules (via `_require_language_user`) but cannot
    change which rules are active for a project.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    user_role_names = {(role.name or "").strip().lower() for role in user.roles}
    if not (user_role_names & RULES_EDIT_ROLES):
        raise HTTPException(
            status_code=403,
            detail=(
                "Only Admin or Project Manager can edit the Rules selection. "
                f"Your roles: {', '.join(sorted(user_role_names)) or 'none'}"
            ),
        )
    return user


# ── Pydantic Request Models ──────────────────────────────────────────────────

class SaveRulesRequest(BaseModel):
    profile_key: Optional[str] = None            # single-style (backward compat)
    profile_keys: Optional[list[str]] = None     # multi-style (new)
    rules: Optional[list[dict[str, Any]]] = None
    variant_to_canonical: Optional[dict[str, str]] = None
    profile_name: Optional[str] = None
    note: Optional[str] = None
    # Workbook-driven dash/hyphen style axis — "all" | "mw_dictionary" |
    # "chicago_ama_apa". Omit to inherit the project's existing value
    # (or the backward-compatible default of "all").
    dash_profile: Optional[str] = None
    # Scope C per-rule overrides. Sparse: ``{rule_id: {enabled?: bool,
    # tool_behaviour?: 'flag' | 'auto_replace'}}``. Applies to BOTH profile
    # rules and workbook rules — the engine merges on top of each rule's
    # file default at analyze time. Omit to inherit the project's existing
    # overrides map.
    rule_overrides: Optional[dict[str, dict[str, Any]]] = None
    # Phase B abbreviations settings. Omit to inherit the project's
    # existing values. ``audience`` is 'general' | 'professional';
    # ``min_uses`` is a positive integer (workbook default 2).
    audience: Optional[str] = None
    min_uses: Optional[int] = None
    # Phase C AB16: scope_reset. When True, first-use rules re-fire at
    # every detectable scope boundary. Phase C ships per-paragraph as a
    # crude approximation; Phase D will add real boundary detection.
    scope_reset: Optional[bool] = None
    # Medical Terminology workbook (M-D): per-project style profile.
    # 'All' | 'US spelling' | 'UK spelling' | 'Possessive' | 'Nonpossessive'.
    # Omit to inherit the project's existing value (default 'All').
    medical_style_profile: Optional[str] = None
    # UK/US Spelling workbook (S-C): per-project document variant for
    # direction-aware regional spelling. 'en-US' | 'en-GB' | 'en-GB-oxendict'.
    # Omit to inherit the project's existing value (default inferred
    # from profile_keys[0]).
    document_variant: Optional[str] = None


class CustomRuleRequest(BaseModel):
    """Scope D: a user-authored regex rule promoted from the editor's
    regex playground into persistent project rules. The service layer
    validates ``pattern``, ``flags``, ``replacement``, ``category``,
    ``severity`` and ``tool_behaviour`` — see
    ``language_rule_service._validate_custom_rule``."""
    pattern: str
    replacement: Optional[str] = None
    flags: Optional[list[str]] = None
    message: Optional[str] = None
    category: Optional[str] = None
    severity: Optional[str] = None
    tool_behaviour: Optional[str] = None
    id: Optional[str] = None


class DecisionRequest(BaseModel):
    status: str  # accepted | edited | rejected | highlighted
    edited_text: Optional[str] = None
    reviewer: Optional[str] = "editor"
    # Populated only when status == 'rejected'. 'once' ignores this single
    # occurrence; 'always' cascades the rejection across every pending
    # finding in the same job that shares (rule_id, original_text). Null /
    # omitted on a reject payload defaults to 'once' server-side so legacy
    # single-button Ignore clients stay compatible.
    ignore_scope: Optional[str] = None


class BatchDecisionItem(BaseModel):
    finding_id: int
    edited_text: Optional[str] = None


class BatchDecideRequest(BaseModel):
    """Bulk decide payload. ``status`` applies to every item; per-item
    ``edited_text`` is only consulted when ``status == 'edited'``. The
    client can mix any subset of a single job's pending findings — the
    endpoint silently skips ones that don't belong to the job rather
    than failing the whole batch (partial-failure semantics)."""
    status: str  # accepted | edited | rejected | highlighted
    reviewer: Optional[str] = "editor"
    decisions: list[BatchDecisionItem]
    # Mirrors the single-finding endpoint. Applies to every item when the
    # batch status is 'rejected'; ignored for other statuses.
    ignore_scope: Optional[str] = None


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/projects/{project_id}/language-rules")
def get_project_rules(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Fetch current project language rules from CE support along with available base profiles.

    Scope C: the response also carries the 875 Hyphenation workbook rules
    normalised into the unified LanguageRule wire shape with the project's
    per-rule overrides merged on top, plus a cheap summary tuple for the
    Rules Picker header stats.
    """
    _require_language_user(current_user)
    active_rules = get_project_language_rules(db, project_id=project_id)
    available_profiles = get_available_style_profiles()

    from app.processing.language_editing import workbook_rules_surface as _ws
    overrides = active_rules.get("rule_overrides") or {}
    try:
        hyphen_rules = _ws.list_hyphenation_rules(overrides)
        hyphen_summary = _ws.hyphenation_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface hyphenation workbook rules: %s", exc)
        hyphen_rules = []
        hyphen_summary = {"total": 0, "enabled": 0, "flag": 0, "auto_replace": 0}
    try:
        abbr_rules = _ws.list_abbreviation_rules(overrides)
        abbr_summary = _ws.abbreviation_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface abbreviations workbook rules: %s", exc)
        abbr_rules = []
        abbr_summary = {"total": 0, "enabled": 0, "flag": 0, "auto_replace": 0}
    try:
        medical_rules = _ws.list_medical_terms_rules(overrides)
        medical_summary = _ws.medical_terms_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface medical terms workbook rules: %s", exc)
        medical_rules = []
        medical_summary = {"total": 0, "enabled": 0, "flag": 0, "auto_replace": 0}
    try:
        uk_us_rules = _ws.list_uk_us_spelling_rules(overrides)
        uk_us_summary = _ws.uk_us_spelling_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface uk_us spelling workbook rules: %s", exc)
        uk_us_rules = []
        uk_us_summary = {"total": 0, "enabled": 0, "flag": 0, "auto_replace": 0}
    try:
        lww_ne_rules = _ws.list_lww_ne_rules(overrides)
        lww_ne_summary = _ws.lww_ne_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface LWW-NE workbook rules: %s", exc)
        lww_ne_rules = []
        lww_ne_summary = {"total": 0, "enabled": 0, "flag": 0, "auto_replace": 0}
    try:
        basic_grammar_rules = _ws.list_basic_grammar_rules(overrides)
        basic_grammar_summary = _ws.basic_grammar_rule_summary(overrides)
    except Exception as exc:
        logger.warning("Failed to surface Basic Grammar workbook rules: %s", exc)
        basic_grammar_rules = []
        basic_grammar_summary = {"total": 0, "enabled": 0, "reused": 0, "disabled": 0,
                                 "manual_review": 0, "flag": 0, "auto_replace": 0}

    # Scope D: user-authored custom regex rules. Each entry is normalised
    # by the service at save time; here we only apply the per-rule
    # override map on top so the Rules Picker renders the same wire shape
    # as workbook rules (enabled flag + tool_behaviour + override badge).
    custom_rules: list[dict[str, Any]] = []
    for raw in (active_rules.get("custom_rules") or []):
        if not isinstance(raw, dict):
            continue
        rule = dict(raw)
        rule.setdefault("source_of", "custom")
        rule.setdefault("origin", "custom")
        o = overrides.get(rule.get("id") or "")
        if isinstance(o, dict):
            if "enabled" in o:
                rule["enabled"] = bool(o["enabled"])
            if o.get("tool_behaviour") in ("flag", "auto_replace"):
                rule["tool_behaviour"] = o["tool_behaviour"]
            rule["is_overridden"] = True
            rule["override"] = {k: v for k, v in o.items() if k in ("enabled", "tool_behaviour")}
        custom_rules.append(rule)
    custom_summary = {
        "total": len(custom_rules),
        "enabled": sum(1 for r in custom_rules if r.get("enabled", True)),
        "flag": sum(1 for r in custom_rules if (r.get("tool_behaviour") or "flag") == "flag"),
        "auto_replace": sum(1 for r in custom_rules if r.get("tool_behaviour") == "auto_replace"),
    }

    return {
        "active_rules": active_rules,
        "available_profiles": available_profiles,
        "workbook_rules": {
            "hyphenation": hyphen_rules,
            "abbreviations": abbr_rules,
            "medical_terms": medical_rules,
            "uk_us_spelling": uk_us_rules,
            "lww_ne": lww_ne_rules,
            "basic_grammar": basic_grammar_rules,
            "custom": custom_rules,
        },
        "workbook_summary": {
            "hyphenation": hyphen_summary,
            "abbreviations": abbr_summary,
            "medical_terms": medical_summary,
            "uk_us_spelling": uk_us_summary,
            "lww_ne": lww_ne_summary,
            "basic_grammar": basic_grammar_summary,
            "custom": custom_summary,
        },
    }


@router.post("/projects/{project_id}/language-rules")
def update_project_rules(
    project_id: int,
    body: SaveRulesRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
    user=Depends(get_current_user_from_cookie)
):
    """Save/update project language rules, syncing JSON to project's CE support folder.

    Only Admin or Project Manager may change the selection. An audit row is
    written to `project_language_rules_history` capturing the full previous
    and new rule sets plus a summary of which rule IDs were enabled/disabled.
    """
    _require_rules_editor(current_user)
    # Reconcile single vs multi-style payloads (frontend may send either).
    pkeys = body.profile_keys
    if not pkeys:
        pkeys = [body.profile_key] if body.profile_key else ["uk"]
    try:
        # If the client omits dash_profile / rule_overrides, honour whatever
        # the project already had on disk — "no change" semantics for a
        # partial save.
        existing = None
        dash_profile = body.dash_profile
        if dash_profile is None:
            # Preserve an explicit admin-set profile, but DERIVE from the
            # incoming ``profile_keys`` when the persisted value is the
            # legacy default ``"all"`` (the only value today's Rules UI
            # can produce). Without this, picking Chicago in the UI would
            # silently keep the ``"all"`` profile and the engine would
            # never fire the Chicago-specific en-dash rules. ``None`` is
            # passed through to the service when neither the persisted
            # value nor the new ``profile_keys`` yield a dash profile —
            # the service then applies its own default.
            existing = existing or get_project_language_rules(db, project_id=project_id)
            persisted = existing.get("dash_profile")
            if persisted in (None, DEFAULT_DASH_PROFILE):
                dash_profile = None   # let the service derive from pkeys
            else:
                dash_profile = persisted
        rule_overrides = body.rule_overrides
        if rule_overrides is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            rule_overrides = existing.get("rule_overrides") or {}
        audience = body.audience
        if audience is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            audience = existing.get("audience")
        min_uses = body.min_uses
        if min_uses is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            min_uses = existing.get("min_uses")
        scope_reset = body.scope_reset
        if scope_reset is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            scope_reset = existing.get("scope_reset")
        medical_style_profile = body.medical_style_profile
        if medical_style_profile is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            medical_style_profile = existing.get("medical_style_profile")
        document_variant = body.document_variant
        if document_variant is None:
            existing = existing or get_project_language_rules(db, project_id=project_id)
            document_variant = existing.get("document_variant")
        # Scope D: the main save endpoint never clobbers custom_rules — a
        # style-profile switch or override toggle should preserve the
        # project's authored rules. Dedicated POST/DELETE endpoints handle
        # mutations to that list.
        existing = existing or get_project_language_rules(db, project_id=project_id)
        preserved_custom = existing.get("custom_rules") or []
        updated = save_project_language_rules(
            db,
            project_id=project_id,
            profile_keys=pkeys,
            rules=body.rules,
            variant_to_canonical=body.variant_to_canonical,
            profile_name=body.profile_name,
            changed_by_id=current_user.id,
            note=body.note,
            dash_profile=dash_profile,
            rule_overrides=rule_overrides,
            audience=audience,
            min_uses=min_uses,
            scope_reset=scope_reset,
            custom_rules=preserved_custom,
            medical_style_profile=medical_style_profile,
            document_variant=document_variant,
        )
        db.commit()
        return {"ok": True, "rules": updated}
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error("Failed to update language rules: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/projects/{project_id}/language-rules/custom")
def add_custom_rule(
    project_id: int,
    body: CustomRuleRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Scope D: persist a user-authored regex rule.

    Admin / Project Manager only (same gate as rule-selection edits).
    Returns the stored rule dict including the generated id. On a
    validation failure (bad regex, duplicate id, unknown category),
    responds 400 with the service's user-facing error message.
    """
    _require_rules_editor(current_user)
    try:
        new_rule = add_project_custom_rule(
            db,
            project_id=project_id,
            draft=body.model_dump(exclude_none=True),
            created_by_id=current_user.id,
        )
        db.commit()
        return {"ok": True, "rule": new_rule}
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error("Failed to add custom language rule: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.delete("/projects/{project_id}/language-rules/custom/{rule_id}")
def remove_custom_rule(
    project_id: int,
    rule_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Scope D: delete a user-authored regex rule by id."""
    _require_rules_editor(current_user)
    try:
        removed = delete_project_custom_rule(
            db, project_id=project_id, rule_id=rule_id,
            changed_by_id=current_user.id,
        )
        if not removed:
            raise HTTPException(status_code=404, detail=f"Custom rule {rule_id!r} not found")
        db.commit()
        return {"ok": True, "removed": rule_id}
    except HTTPException:
        db.rollback()
        raise
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error("Failed to delete custom language rule: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/projects/{project_id}/language-rules/history")
def get_project_rules_history(
    project_id: int,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Return newest-first audit entries for a project's rule changes."""
    _require_language_user(current_user)
    return {
        "project_id": project_id,
        "history": get_project_language_rules_history(db, project_id=project_id, limit=limit),
    }


@router.get("/projects/{project_id}/language-rules/export")
def export_project_rules_json(
    project_id: int,
    download: bool = False,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Serialise the project's rule selection to JSON.

    Default is inline (``application/json``) for the View-JSON modal. Pass
    ``?download=true`` to return an attachment the browser saves as
    ``{project_code}_language_rules.json``.
    """
    import json as _json
    from fastapi.responses import Response

    _require_language_user(current_user)
    cfg = get_project_language_rules(db, project_id=project_id)
    code = cfg.get("project_code") or f"project-{project_id}"
    body = _json.dumps(cfg, indent=2, ensure_ascii=False)
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{code}_language_rules.json"'
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/projects/{project_id}/language-rules/export.xlsx")
def export_project_rules_xlsx(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Download the project's rule selection as an Excel workbook.

    Mirrors the per-project JSON config (same source — the CE Support JSON on
    disk). The workbook has one sheet "Language Rules" with columns:
    Rule ID, Message/Description, Category, Severity, Type, Enabled,
    Pattern, Replacement. Enabled rules are highlighted; disabled rules are
    greyed out so the editor can scan the active set at a glance.
    """
    import io
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    _require_language_user(current_user)
    cfg = get_project_language_rules(db, project_id=project_id)
    code = cfg.get("project_code") or f"project-{project_id}"
    rules = cfg.get("rules") or []
    enabled_count = sum(1 for r in rules if r.get("enabled", True))

    wb = Workbook()
    ws = wb.active
    ws.title = "Language Rules"

    # ── Metadata header rows ──────────────────────────────────────────────
    thin = Side(border_style="thin", color="DDDDDD")
    border = Border(top=thin, bottom=thin, left=thin, right=thin)
    brand_fill = PatternFill("solid", fgColor="312E81")  # indigo-900
    header_fill = PatternFill("solid", fgColor="EEF2FF")
    enabled_fill = PatternFill("solid", fgColor="ECFDF5")  # emerald-50
    disabled_fill = PatternFill("solid", fgColor="F8FAFC")  # slate-50
    sev_fills = {
        "error":      PatternFill("solid", fgColor="FEE2E2"),  # rose-100
        "warning":    PatternFill("solid", fgColor="FEF3C7"),  # amber-100
        "suggestion": PatternFill("solid", fgColor="DBEAFE"),  # sky-100
    }

    ws["A1"] = "Language Editing Rules"
    ws["A1"].font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    ws["A1"].fill = brand_fill
    ws.merge_cells("A1:H1")
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 32

    meta_rows = [
        ("Project",            code),
        ("Profile",            (cfg.get("profile_key") or "uk").upper()),
        ("Profile name",       cfg.get("name") or ""),
        ("Total rules",        str(len(rules))),
        ("Enabled rules",      f"{enabled_count} / {len(rules)}"),
        ("Variants in dict",   str(len(cfg.get("variant_to_canonical") or {}))),
    ]
    for i, (k, v) in enumerate(meta_rows, start=2):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True, color="475569")
        ws.cell(row=i, column=2, value=v).font = Font(color="0F172A")

    # ── Rules table ───────────────────────────────────────────────────────
    header_row_idx = len(meta_rows) + 3  # one blank gap
    headers = ["Rule ID", "Message / Description", "Category", "Severity", "Type", "Enabled", "Pattern", "Replacement"]
    for col, h in enumerate(headers, start=1):
        c = ws.cell(row=header_row_idx, column=col, value=h)
        c.font = Font(bold=True, color="312E81")
        c.fill = header_fill
        c.alignment = Alignment(vertical="center")
        c.border = border

    for i, r in enumerate(rules, start=header_row_idx + 1):
        enabled = r.get("enabled", True)
        row_fill = enabled_fill if enabled else disabled_fill
        sev = (r.get("severity") or "").lower()
        values = [
            r.get("id", ""),
            r.get("message", ""),
            (r.get("category") or "").title(),
            sev.title(),
            r.get("type", ""),
            "YES" if enabled else "no",
            r.get("pattern", "") or "",
            "" if r.get("replacement") is None else str(r.get("replacement")),
        ]
        for col, val in enumerate(values, start=1):
            c = ws.cell(row=i, column=col, value=val)
            c.fill = row_fill
            c.border = border
            c.alignment = Alignment(vertical="center", wrap_text=col == 2)
            if col == 1:
                c.font = Font(name="Consolas", bold=True, color="0F172A" if enabled else "94A3B8")
            elif col == 4 and sev in sev_fills:
                c.fill = sev_fills[sev]
                c.font = Font(bold=True, color="0F172A" if enabled else "94A3B8")
            elif col == 6:
                c.font = Font(bold=True, color="059669" if enabled else "94A3B8")
                c.alignment = Alignment(horizontal="center", vertical="center")
            elif col in (7, 8):
                c.font = Font(name="Consolas", color="334155" if enabled else "94A3B8")
            else:
                c.font = Font(color="0F172A" if enabled else "94A3B8")

    # Column widths
    widths = [14, 50, 14, 14, 10, 10, 36, 24]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Freeze header
    ws.freeze_panes = ws.cell(row=header_row_idx + 1, column=1)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    headers = {"Content-Disposition": f'attachment; filename="{code}_language_rules.xlsx"'}
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@router.get("/files/{file_id}/language-edit/info")
def get_language_edit_file_info(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Lightweight metadata lookup for the Language Editor header.

    Returns the real uploaded filename + project/chapter identifiers so the
    editor header can render immediately on mount, without waiting for the
    (slow) analyze pass to finish. Separate from `analyze` so switching
    between documents never leaves a stale title on screen.
    """
    _require_language_user(current_user)
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail=f"File ID {file_id} not found.")
    return {
        "file_id": file_record.id,
        "file_name": file_record.filename or "",
        "project_id": file_record.project_id,
        "chapter_id": file_record.chapter_id,
    }


# ─── Analysis cache helpers ──────────────────────────────────────────
#
# A completed ``LanguageEditJob`` is keyed by
# ``(file_id, content_hash, rules_hash)``. A repeat analyze request on
# the same file + configuration short-circuits to the existing job
# instead of rerunning the engine. The UNIQUE constraint on the triple
# also makes the insert race-safe: concurrent callers that both miss
# converge via IntegrityError onto the first writer's job_id.

_FILE_HASH_CHUNK = 1 << 20  # 1 MiB — bounded memory for large DOCX files.


def _sha256_of_file(path: str) -> str:
    """sha256 of the file bytes on disk. ~20ms for a 10 MB DOCX —
    negligible compared to a full engine pass."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(_FILE_HASH_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sha256_of_rules_input(
    project_rules_cfg: dict,
    assigned_term_list_ids: Iterable[int],
) -> str:
    """Canonical sha256 over every analysis-affecting configuration
    input. Any change to any field — including CACHE_VERSION — produces
    a different hash and forces a fresh analyze on the next request."""
    canonical = {
        "cache_version": engine.CACHE_VERSION,
        "profile_key": project_rules_cfg.get("profile_key"),
        "profile_keys": sorted(project_rules_cfg.get("profile_keys") or []),
        "dash_profile": project_rules_cfg.get("dash_profile"),
        "audience": project_rules_cfg.get("audience"),
        "min_uses": project_rules_cfg.get("min_uses"),
        "scope_reset": project_rules_cfg.get("scope_reset"),
        "medical_style_profile": project_rules_cfg.get("medical_style_profile"),
        "document_variant": project_rules_cfg.get("document_variant"),
        "rules": project_rules_cfg.get("rules") or [],
        "custom_rules": project_rules_cfg.get("custom_rules") or [],
        "rule_overrides": project_rules_cfg.get("rule_overrides") or {},
        "variant_to_canonical": project_rules_cfg.get("variant_to_canonical") or {},
        "term_list_ids": sorted(int(tid) for tid in assigned_term_list_ids),
    }
    blob = json.dumps(canonical, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


_UK_PROFILE_KEYS = frozenset({"uk", "canadian"})


def _resolve_document_variant(project_rules_cfg: dict) -> str:
    """Resolve the effective ``document_variant`` for this project.

    Order:
      1. An explicit ``document_variant`` on the project wins.
      2. Else infer from ``profile_keys``: ``uk`` / ``canadian`` → ``en-GB``.
      3. Else ``en-US``.

    Previously both call sites hard-coded ``project_rules_cfg.get(
    "document_variant") or "en-GB"``. That silenced every workbook rule
    tagged ``US only`` (SV-019 collective-noun agreement, PU-010 US
    quote-punct convention, PU-020 US date format) on every project that
    hadn't explicitly set the variant — including the LWW / Wolters
    Kluwer US titles the QA report was built from. Inferring from the
    style profile keeps UK-profiled projects on en-GB without silently
    mislabelling the rest of the fleet."""
    explicit = project_rules_cfg.get("document_variant")
    if explicit:
        return explicit
    profile_keys = project_rules_cfg.get("profile_keys") or []
    for key in profile_keys:
        if str(key).strip().lower() in _UK_PROFILE_KEYS:
            return "en-GB"
    return "en-US"


def _acquire_file_analysis_lock(db: Session, file_id: int) -> None:
    """Postgres: serialise concurrent analyzes on the same file via a
    transaction-scoped advisory lock. SQLite: no-op (tests + dev); the
    UNIQUE constraint on (file_id, content_hash, rules_hash) still
    protects against duplicate singleton rows via IntegrityError."""
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect != "postgresql":
        return
    # ``pg_advisory_xact_lock`` releases automatically at COMMIT /
    # ROLLBACK, so there's no manual cleanup. 64-bit int keyspace;
    # we hash a stable string so two different file_ids can't collide.
    key = int(hashlib.sha256(f"language_edit:{file_id}".encode()).hexdigest()[:15], 16)
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})


def _cached_job_response(
    db: Session,
    job: LanguageEditJob,
    file_record,
    compiled_term_lists,
    spell_check_available: bool,
) -> dict:
    """Shape the analyze response from a cached job row without
    re-running the engine. Mirrors the keys returned by the fresh-
    analyze path so clients can treat both responses identically. The
    added ``cached: true`` flag is additive — existing clients ignore
    unknown keys."""
    counts = (
        db.query(LanguageEditFinding.source, func.count())
        .filter(LanguageEditFinding.job_id == job.job_id)
        .group_by(LanguageEditFinding.source)
        .all()
    )
    by_source = {src or "rule": cnt for src, cnt in counts}
    return {
        "ok": True,
        "cached": True,
        "job_id": job.job_id,
        "total_findings": job.total_findings or sum(by_source.values()),
        "rule_findings": by_source.get("rule", 0),
        "term_matches": by_source.get("term", 0),
        "typo_matches": by_source.get("typo", 0),
        "spell_check_available": spell_check_available,
        "term_lists_applied": [
            {"id": cl.list_id, "name": cl.list_name} for cl in compiled_term_lists
        ],
        "file_name": file_record.filename,
    }


@router.post("/files/{file_id}/language-edit/analyze")
def start_language_edit_analysis(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Triggers rule engine analysis on target manuscript file using active CE support language rules."""
    _require_language_user(current_user)
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail=f"File ID {file_id} not found.")
    wf_access.ensure_can_write_file(db, current_user, file_record)  # assignee / stage owner / Admin

    _resolved_source = _resolve_file_path(file_record.path or "")
    if not _resolved_source:
        raise HTTPException(status_code=400, detail="Target file does not exist on disk.")

    if not file_record.filename.endswith(".docx"):
        raise HTTPException(status_code=400, detail="Language Editing is only supported for .docx files.")

    # Load project language rules from CE support
    project_rules_cfg = get_project_language_rules(db, project_id=file_record.project_id)
    # Scope D: user-authored regex rules sit alongside profile rules.
    # They were validated at save-time so re-compilation here is a cheap
    # repeat check. If one of them was corrupted on disk, drop that single
    # entry rather than failing the whole analyze pass.
    all_rule_dicts = list(project_rules_cfg.get("rules", []))
    for cr in (project_rules_cfg.get("custom_rules") or []):
        if isinstance(cr, dict):
            all_rule_dicts.append(cr)
    rules = load_rules_from_dict(all_rule_dicts)
    dictionary = load_house_style_from_dict(project_rules_cfg.get("variant_to_canonical", {}))

    # Compile the project's assigned term lists once (separate concern from rules).
    from app.processing.language_editing.term_matcher import build_matcher_for_project, find_term_matches
    compiled_term_lists = build_matcher_for_project(db, project_id=file_record.project_id)

    # LWW-NE workbook (Phase 2) — detect whether this project is tagged
    # as an "NE" project per decision Q2a. The term-list assignment is
    # the sole signal: if the project has the LWW_NE term list assigned,
    # the workbook's NE-tagged rows fire. Name-based lookup (with fallback
    # to historical id=11) makes this robust across environments. No new
    # DB schema is required — reuses existing project_term_lists table.
    from app.processing.language_editing import lww_ne as _lww_ne
    try:
        from app.domains.term_lists.models import ProjectTermList
        _assigned_term_list_ids = {
            pt.term_list_id for pt in
            db.query(ProjectTermList)
              .filter(ProjectTermList.project_id == file_record.project_id)
              .all()
        }
        _lww_ne_id = _lww_ne.get_lww_ne_term_list_id(db)
        is_lww_ne_project = _lww_ne_id in _assigned_term_list_ids
    except Exception:
        logger.exception(
            "Failed to resolve LWW-NE project status for project_id=%s; "
            "defaulting to False (NE-tagged workbook rows will not fire)",
            file_record.project_id,
        )
        is_lww_ne_project = False
    project_profile_keys = project_rules_cfg.get("profile_keys") or []

    # ─── Cache lookup ────────────────────────────────────────────────
    # Compute the (file, config) cache key and short-circuit to the
    # existing job if a matching one is already persisted. All setup
    # above is cheap; the expensive work (spell-checker setup, DOCX
    # read + classify, the engine loop below, bulk insert of findings)
    # is what we skip.
    #
    # Postgres: serialise concurrent analyzes on the same file via a
    # transaction-scoped advisory lock. The job row is only FLUSHED
    # (not committed) until its findings are saved, so the lock is held
    # for the whole analysis: a second caller waits, then hits the
    # cache with the complete result. A crash or timeout rolls the job
    # back instead of leaving an empty row that would be served as a
    # "cached" result. SQLite: no-op; the UNIQUE constraint on
    # (file_id, content_hash, rules_hash) still prevents duplicate rows
    # via IntegrityError.
    t_analyze = time.perf_counter()
    try:
        content_hash = _sha256_of_file(_resolved_source)
    except OSError as exc:
        logger.error("Failed to hash DOCX for cache lookup: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to read target DOCX file.")
    rules_hash = _sha256_of_rules_input(project_rules_cfg, _assigned_term_list_ids)

    _acquire_file_analysis_lock(db, file_record.id)

    cached = (
        db.query(LanguageEditJob)
        .filter(
            LanguageEditJob.file_id == file_record.id,
            LanguageEditJob.content_hash == content_hash,
            LanguageEditJob.rules_hash == rules_hash,
            LanguageEditJob.status.in_(("in_review", "completed")),
        )
        .order_by(LanguageEditJob.created_at.desc())
        .first()
    )
    if cached is not None:
        logger.info(
            "langedit analyze file=%s job=%s cache=hit total=%.2fs",
            file_record.id, cached.job_id, time.perf_counter() - t_analyze,
        )
        return _cached_job_response(
            db, cached, file_record, compiled_term_lists,
            spell_check.SpellChecker is not None,
        )

    # Build the spell-check whitelist once per analyze run. Terms, house-style
    # canonical pairs, and UK/US pair words are all considered correct — so
    # pyspellchecker won't flag them as typos.
    try:
        from app.processing.manuscript_core.data.uk_us_pairs import UK_US_PAIRS  # type: ignore
    except Exception:
        UK_US_PAIRS = []  # type: ignore
    term_vocab: list[str] = []
    for cl in compiled_term_lists:
        # CompiledTermList.term_lookup is {lowercased_term: term_id}.
        lookup = getattr(cl, "term_lookup", None)
        if isinstance(lookup, dict):
            term_vocab.extend(lookup.keys())
    # Client-supplied custom dictionaries (medical / pharmaceutical / etc.)
    # loaded from app/processing/language_editing/config/dictionaries/ plus
    # anything listed in $CMS_LANGEDIT_CUSTOM_DICTS. Cached per-process.
    custom_dict_words = custom_dict.load_all_custom_dicts()
    # Medical Terminology workbook preferred spellings (1055 entries) feed
    # the spell-check whitelist so correct medical terms never surface as
    # typos. Applied globally — the workbook is enabled for every project.
    from app.processing.language_editing import medical_terms as _medical_terms
    try:
        medical_whitelist = _medical_terms.preferred_terms()
    except Exception as exc:
        logger.warning("Failed to load medical terms whitelist: %s", exc)
        medical_whitelist = frozenset()

    # UK/US Spelling workbook: feed pyspellchecker whitelist with the
    # project's preferred spellings for the active document_variant,
    # plus the 552 Common_Spellings (always-valid words like advertise /
    # advise / comprise) and the Protected_Terms phrases (WHO / ISO /
    # NIH …). Direction-aware — a UK project gets 'colour', 'organise'
    # etc; a US project gets 'color', 'organize'.
    from app.processing.language_editing import uk_us_spelling as _uk_us
    document_variant = _resolve_document_variant(project_rules_cfg)
    try:
        uk_us_whitelist = _uk_us.preferred_terms_for(document_variant)
        uk_us_common = _uk_us._common_spellings_lc()
        uk_us_protected = _uk_us.protected_phrases()
    except Exception as exc:
        logger.warning("Failed to load uk_us_spelling whitelist: %s", exc)
        uk_us_whitelist = frozenset()
        uk_us_common = frozenset()
        uk_us_protected = []
    spell_whitelist = spell_check.build_whitelist(
        variant_to_canonical=project_rules_cfg.get("variant_to_canonical", {}),
        uk_us_pairs=UK_US_PAIRS,
        term_vocabulary=term_vocab,
        extras=(
            list(custom_dict_words)
            + list(medical_whitelist)
            + list(uk_us_whitelist)
            + list(uk_us_common)
            + uk_us_protected
        ),
    )
    # Also feed custom dict words into pyspellchecker's known-word frequency
    # table so morphological variants (plurals, -ed forms) of a dic entry
    # resolve via spell_check._morph_variants without needing every form in
    # the dic.
    spell_checker = spell_check.get_spell_checker(
        custom_words=custom_dict_words,
    )  # None if pyspellchecker missing

    # Read paragraphs from DOCX
    try:
        doc_obj, paragraphs = docx_io.read_paragraphs(_resolved_source)
    except Exception as exc:
        logger.error("Failed to read DOCX at %s: %s", _resolved_source, exc)
        raise HTTPException(status_code=500, detail="Failed to read target DOCX file.")

    # Phase D: paragraph-role metadata for the abbreviations module.
    # ``classify_paragraphs`` walks every paragraph in the raw doc
    # (headings + body + tables + figures + abstract) so AB11 / AB12 /
    # AB15 / AB16 can branch on role. Legacy rule families ignore the
    # map; AB01-AB10 still fire using the filtered body ``paragraphs``.
    try:
        para_roles = docx_io.classify_paragraphs(doc_obj)
    except Exception as exc:
        logger.warning("Failed to classify paragraphs for Phase D: %s", exc)
        para_roles = {}

    job_uuid = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S_") + str(uuid.uuid4())[:8]
    job = LanguageEditJob(
        job_id=job_uuid,
        file_id=file_record.id,
        project_id=file_record.project_id,
        status="in_review",
        total_findings=0,
        content_hash=content_hash,
        rules_hash=rules_hash,
    )
    db.add(job)
    try:
        # Flush, not commit: the job and its findings become visible to
        # other requests in ONE commit at the end (see the cache-lookup
        # comment above).
        db.flush()
    except IntegrityError:
        # A concurrent analyze finished between our cache-miss check and
        # our insert. Roll back, refetch the winner, and return its
        # cached response — both callers now share the same job_id.
        db.rollback()
        winner = (
            db.query(LanguageEditJob)
            .filter(
                LanguageEditJob.file_id == file_record.id,
                LanguageEditJob.content_hash == content_hash,
                LanguageEditJob.rules_hash == rules_hash,
            )
            .order_by(LanguageEditJob.created_at.desc())
            .first()
        )
        if winner is None:
            # Extraordinarily unlikely — unique-constraint error with no
            # row. Fall through and raise so the client retries.
            raise HTTPException(status_code=500, detail="Analyze race resolution failed.")
        return _cached_job_response(
            db, winner, file_record, compiled_term_lists, spell_checker is not None,
        )

    total_findings_count = 0
    term_match_count = 0
    typo_count = 0
    findings_to_insert = []

    # Only word-level rule categories can dedupe a typo. A sentence-level
    # finding spans many words and legitimately coexists with a typo inside
    # it (different issues: sentence rewrite vs word spelling). Hyphenation
    # (workbook rules) is word-level and belongs in this set so a hyphen
    # fix on "age related" doesn't also surface as a typo on "related".
    _TYPO_DEDUP_CATEGORIES = {"spelling", "grammar", "compounds", "bias", "hyphenation", "medical_terms"}

    # Resolved dash profile. Workbook default is "all"; the service layer
    # has already backfilled this on load so legacy projects behave sanely.
    from app.processing.language_editing import hyphen_dash as _hyphen_dash
    dash_profile = project_rules_cfg.get("dash_profile") or "all"
    # Scope C: per-rule overrides apply to both profile rules (enable flag)
    # and workbook rules (enable + tool_behaviour). None → engine sees {}.
    rule_overrides = project_rules_cfg.get("rule_overrides") or {}
    # Phase B abbreviations settings — defaults applied here so project
    # configs without the fields keep working. Phase E adds the Rules
    # Picker UI; the fields are already round-trippable via the sidecar.
    audience = project_rules_cfg.get("audience") or "general"
    min_uses_raw = project_rules_cfg.get("min_uses")
    try:
        min_uses = int(min_uses_raw) if min_uses_raw is not None else 2
    except (TypeError, ValueError):
        min_uses = 2
    scope_reset = bool(project_rules_cfg.get("scope_reset") or False)
    # Medical Terminology workbook: style profile gates the ~313 subprofile
    # rules (US spelling, Possessive, Nonpossessive). ``All``-tagged rules
    # always fire. Default ``All`` keeps subprofile rules silent until the
    # project opts in via the Rules Picker.
    medical_style_profile = project_rules_cfg.get("medical_style_profile") or "All"
    # Re-use the document_variant resolved above for the spell-check
    # whitelist — it drives direction-aware uk_us_spelling finding emission.

    # Pre-compute the document-scope abbreviation state ONCE per analyze
    # request (or ONCE per paragraph when scope_reset is True — crude
    # Phase-C fallback until Phase D ships real boundary detection).
    # The per-paragraph loop below threads it into every engine.analyze
    # call so the abbreviations module can emit AB01 / AB02 / AB03 /
    # AB04 / AB05 / AB06 / AB07 / AB10 findings with full cross-paragraph
    # awareness.
    from app.processing.language_editing import abbreviations as _ab

    # Phase D: include heading / caption / table / figure paragraphs in
    # the state build so AB11 / AB12 / AB15 can see occurrences there.
    # ``paragraphs`` from read_paragraphs filters them out for the
    # existing rule families; we add them back via para_roles.text for
    # the abbreviation state only. The engine's per-paragraph analyze
    # loop still iterates only ``paragraphs`` — rules anchored to
    # heading/table paragraphs fire via Phase D's role-aware emitters
    # when the router passes those paragraphs separately below.
    #
    # References MUST be filtered out of the state build. The
    # per-paragraph gate below already blocks finding emission on
    # them, but the document-scope AB state (AB01 / AB02 / AB04 / AB05
    # / AB10) would otherwise count abbreviations inside reference
    # entries toward first-use / article-agreement tracking — the
    # exact pollution that leaks AB10 "aan" findings into body
    # paragraphs. ``read_paragraphs`` already drops entries carrying
    # REF-* styles and entries inside ``<ref-open>``/``<ref-close>``;
    # the filter here is a belt-and-braces catch for conventions it
    # can't detect (plain ``References`` heading followed by
    # Normal-styled entries — see ``classify_paragraphs``).
    def _roles_mark_as_reference(roles: dict) -> bool:
        return bool(roles.get("in_references") or roles.get("role") == "reference")

    body_para_set = {pi for pi, _ in paragraphs}
    enriched_paragraphs = [
        (pi, txt) for pi, txt in paragraphs
        if not _roles_mark_as_reference((para_roles or {}).get(pi) or {})
    ]
    for pi, roles in (para_roles or {}).items():
        if pi in body_para_set:
            continue
        if _roles_mark_as_reference(roles):
            continue
        if roles.get("role") in ("heading", "title", "caption") or roles.get("in_table") or roles.get("in_figure") or roles.get("in_abstract"):
            txt = (roles.get("text") or "").strip()
            if txt:
                enriched_paragraphs.append((pi, roles.get("text") or ""))
    enriched_paragraphs.sort(key=lambda t: t[0])

    def _build_state_for(paras):
        try:
            return _ab.build_document_state(
                paras, audience=audience, min_uses=min_uses,
                rule_overrides=rule_overrides, para_roles=para_roles,
            )
        except Exception as exc:
            logger.warning("Failed to build abbreviations document state: %s", exc)
            return {}

    if scope_reset:
        # Phase D: when chapter_boundary metadata is available, split by
        # chapter boundaries rather than per paragraph. Each chapter
        # gets its own document state; first-use rules re-fire at each
        # chapter's first mention. Falls back to per-paragraph when no
        # boundaries are detected (short documents).
        chapter_bounds = sorted(
            pi for pi, r in (para_roles or {}).items() if r.get("chapter_boundary")
        )
        abbr_state_by_para: dict[int, dict] = {}
        if chapter_bounds:
            # Build a chapter → [(para_idx, text), …] grouping.
            scopes: list[list[tuple[int, str]]] = [[]]
            cur_boundary_iter = iter(chapter_bounds)
            next_bound = next(cur_boundary_iter, None)
            for pi, pt in enriched_paragraphs:
                while next_bound is not None and pi >= next_bound:
                    scopes.append([])
                    next_bound = next(cur_boundary_iter, None)
                scopes[-1].append((pi, pt))
            for scope in scopes:
                if not scope:
                    continue
                scope_state = _build_state_for(scope)
                for pi, _ in scope:
                    abbr_state_by_para[pi] = scope_state
        else:
            # No chapter boundaries detected → fall back to per-paragraph.
            for pi, pt in enriched_paragraphs:
                abbr_state_by_para[pi] = _build_state_for([(pi, pt)])
        abbr_state = None
    else:
        abbr_state_by_para = None
        abbr_state = _build_state_for(enriched_paragraphs)

    # Basic Grammar workbook (420 rules): document-scope detectors
    # GK-001/002/003 need counters over the whole manuscript (``-ise``
    # vs ``-ize`` majority, straight vs curly quote majority, serial
    # comma mix) so the per-paragraph analyzer can flag the minority
    # side. One pre-pass per analyze job keeps the per-paragraph call
    # path O(1) for this workbook.
    #
    # Critical: the state must be built from body paragraphs ONLY.
    # ``enriched_paragraphs`` (used by the abbreviation module) adds
    # heading / caption / table / figure / abstract paragraphs back in
    # for AB11 / AB12 / AB15 — feeding those to basic_grammar would
    # count ``-ise`` / ``-ize`` and quote-style usage inside excluded
    # regions and pollute document-wide consistency decisions. We
    # therefore filter against the same exclusion predicate the per-
    # paragraph analyze loop uses below.
    def _basic_grammar_input_paragraphs() -> list[tuple[int, str]]:
        """Body-only paragraph list for the doc-scope detectors.

        Mirrors the router's main-loop exclusion predicate exactly
        (see ``_EXCLUDED_ROLES`` / ``_EXCLUDED_REGION_FLAGS`` below).
        A drift would let GK-002 count quote characters that live
        inside a table / extract / references region, polluting the
        majority / minority decision."""
        out: list[tuple[int, str]] = []
        for pi, txt in paragraphs:
            roles = (para_roles or {}).get(pi) or {}
            if roles.get("role") in (
                "heading", "title", "reference", "caption", "extract",
            ):
                continue
            if any(roles.get(flag) for flag in (
                "in_table", "in_figure", "in_abstract", "in_epigraph",
                "in_src", "in_extract", "in_references",
            )):
                continue
            out.append((pi, txt))
        return out

    try:
        from app.processing.language_editing import basic_grammar as _basic_grammar

        def _strip_quoted_runs(txt: str) -> str:
            """Replace every ``"..."`` / ``“...”`` / ``«...»`` with
            space of equal length so GK-002's quote-character counter
            does not count content INSIDE quoted passages. Preserves
            paragraph length (offsets stay valid) while blanking the
            chars that would otherwise feed the majority/minority
            vote for the whole document."""
            spans = engine.build_quoted_text_spans(txt)
            if not spans:
                return txt
            chars = list(txt)
            for s, e in spans:
                for i in range(s, min(e, len(chars))):
                    chars[i] = " "
            return "".join(chars)

        body_for_state = [
            (pi, _strip_quoted_runs(t)) for pi, t in _basic_grammar_input_paragraphs()
        ]
        basic_grammar_state = _basic_grammar.build_document_state(body_for_state)
    except Exception:
        logger.exception(
            "Failed to build basic_grammar document state; doc-scope rules "
            "(GK-001/002/003) will stay silent for this analyze",
        )
        basic_grammar_state = {}

    # Genus-Species workbook pre-pass. Two pieces of state:
    #   * first_full_use — earliest full-binomial per genus (powers
    #     GS-001 "abbreviation before full").
    #   * italic_spans_by_para — real italic character ranges from
    #     each paragraph's ``w:r`` runs (powers GS-003 — a genus /
    #     species span that is NOT fully italicised is a real
    #     formatting violation; a span that IS italicised silently
    #     passes). Without this map GS-003 stays silent rather than
    #     firing a bogus reminder on correct text.
    # Shares the same body-only paragraph filter as the basic grammar
    # pre-pass so headings / tables / references don't count as
    # "the genus was introduced here".
    try:
        from app.processing.language_editing import genus_species as _genus_species

        italic_spans = docx_io.build_italic_spans_by_para(doc_obj)
        genus_species_state = _genus_species.build_document_state(
            _basic_grammar_input_paragraphs(),
            italic_spans_by_para=italic_spans,
        )
    except Exception:
        logger.exception(
            "Failed to build genus_species document state; GS-001 and "
            "GS-003 may over-flag on the first affected paragraph",
        )
        genus_species_state = {}

    # Project-Specific Terms pre-pass. Pulls the active configuration
    # from ``Project.file_details['project_specific']`` and compiles
    # each selected term into a regex once per analyze. Empty config
    # ⇒ ``enabled: False`` ⇒ the per-paragraph detector returns
    # immediately. Projects without the feature pay zero.
    try:
        _ps_cfg = _get_project_specific_config(db, file_record.project_id)
        project_specific_state = project_specific.build_document_state(_ps_cfg)
    except Exception:
        logger.exception(
            "Failed to build project_specific document state; feature "
            "will stay silent for this analyze",
        )
        project_specific_state = {"enabled": False, "compiled": [], "preferred": None}

    # Paragraph-level exclusion: six document regions must bypass ALL
    # language-editing analysis — ``ref`` / ``epigraph`` / ``heading`` /
    # ``src`` / ``table`` / ``extract`` from the user's spec, plus
    # ``figure`` / ``abstract`` that were already in scope. Two of the
    # six user-named tags (``ref``, ``heading``) are also partially
    # dropped at extraction time by ``docx_io.read_paragraphs``; the
    # remaining four (``table``, ``epigraph``, ``src``, ``extract``)
    # carry through as body paragraphs with a role flag and are
    # skipped here. ``references`` is a new region tag for bibliography
    # sections typeset in Normal paragraphs with only a
    # ``<references>…</references>`` wrapper (common in non-templated
    # manuscripts).
    #
    # Centralising the gate in the single analyze loop covers every
    # rule family (grammar, spelling, abbreviations, medical_terms,
    # hyphenation, lww_ne, workbook rules, custom rules, spell_check,
    # term_matcher) in one place — no per-rule changes needed.
    _EXCLUDED_ROLES = {"heading", "title", "reference", "caption", "extract"}
    _EXCLUDED_REGION_FLAGS = (
        "in_table", "in_figure", "in_abstract", "in_epigraph", "in_src",
        "in_extract", "in_references",
    )

    def _is_excluded_paragraph(idx: int) -> bool:
        roles = (para_roles or {}).get(idx) or {}
        if roles.get("role") in _EXCLUDED_ROLES:
            return True
        return any(roles.get(flag) for flag in _EXCLUDED_REGION_FLAGS)

    # One cache for the whole document so pyspellchecker's Levenshtein
    # candidates() and Merriam-Webster verify() each run at most once
    # per unique unknown word across the ENTIRE document, not once per
    # paragraph. A medical textbook chapter with 270+ paragraphs would
    # previously call candidates() multiple hundreds of times for a
    # single surface like "zoledronate"; now it's one call total. See
    # ``spell_check.new_document_cache`` for the shape.
    _doc_spell_cache = spell_check.new_document_cache()
    _t_per_para_loop = time.perf_counter()

    for para_idx, text in paragraphs:
        if _is_excluded_paragraph(para_idx):
            # Paragraph lives inside an excluded region (table, figure,
            # abstract, epigraph, src block) or carries an excluded role
            # (heading, title, reference, caption). Skip all finding
            # emission — original text and tag structure stay intact
            # because we never write back to it.
            continue
        sents = segmenter.sentences(text)
        # Compute protected spans ONCE per paragraph and feed to both
        # analyze() and spell_check so a protected shape (COVID-19, DOI,
        # ISBN, gene symbol, …) is excluded from every detector in lock-step.
        try:
            protected_spans = _hyphen_dash.build_protected_spans(
                text, dash_profile=dash_profile,
            )
        except Exception:
            protected_spans = []
        # Additionally mask every ``"..."`` / ``“...”`` / ``«...»`` run
        # so Language Editing findings do not fire inside quoted text
        # (per spec: "exclude text inside double quotation marks").
        # Merged into the same protected_spans list — every downstream
        # consumer (engine, hyphen_dash, spell_check, term_matcher,
        # basic_grammar) already honours this list.
        try:
            quoted_spans = engine.build_quoted_text_spans(text)
            if quoted_spans:
                merged = sorted(list(protected_spans) + quoted_spans)
                dedup: list[tuple[int, int]] = []
                for s, e in merged:
                    if dedup and s <= dedup[-1][1]:
                        dedup[-1] = (dedup[-1][0], max(dedup[-1][1], e))
                    else:
                        dedup.append((s, e))
                protected_spans = dedup
        except Exception:
            logger.exception(
                "Failed to compute quoted-text spans for para %s; "
                "quoted text will NOT be excluded for this paragraph",
                para_idx,
            )
        found = engine.analyze(
            text, rules, dictionary, sents,
            dash_profile=dash_profile,
            protected_spans=protected_spans,
            rule_overrides=rule_overrides,
            para_idx=para_idx,
            abbr_state=(
                abbr_state_by_para.get(para_idx, {}) if abbr_state_by_para is not None else abbr_state
            ),
            audience=audience,
            min_uses=min_uses,
            para_roles=para_roles,
            medical_style_profile=medical_style_profile,
            document_variant=document_variant,
            project_profile_keys=project_profile_keys,
            is_lww_ne_project=is_lww_ne_project,
            basic_grammar_state=basic_grammar_state,
            genus_species_state=genus_species_state,
            project_specific_state=project_specific_state,
        )
        # Build exact-span dedup set: only (start, end) pairs from word-level
        # rules — so a Sentence finding covering a whole clause doesn't
        # suppress real typos inside it.
        rule_spans: list[tuple[int, int]] = []
        for fd in found:
            total_findings_count += 1
            if fd.category in _TYPO_DEDUP_CATEGORIES:
                rule_spans.append((fd.start, fd.end))
            finding_row = LanguageEditFinding(
                job_id=job_uuid,
                file_id=file_record.id,
                para_index=para_idx,
                start_offset=fd.start,
                end_offset=fd.end,
                rule_id=fd.rule_id,
                category=fd.category,
                severity=fd.severity,
                original_text=fd.original,
                suggestion=fd.suggestion,
                message=fd.message,
                autofixable=fd.autofixable,
                status="pending",
                source="rule",
                alt_suggestions=list(getattr(fd, "alt_suggestions", []) or []) or None,
            )
            findings_to_insert.append(finding_row)

        # Typo scan (pyspellchecker). Skipped automatically if the lib isn't
        # importable. Category = "typo" so it's a distinct chip in the UI,
        # never conflated with the existing "spelling" (house-style) findings.
        #
        # Every typo flows through the shared ``finding_sanitizer`` so the
        # structural FP guarantees (NFC-identity drop, inverted / zero-width
        # span drop, empty-suggestion drop, control-char drop) run in lock
        # step with the engine's workbook findings. Advisory flagging is
        # irrelevant here — a typo is always actionable.
        raw_typos = list(spell_check.spell_check_paragraph(
            text, spell_checker,
            whitelist=spell_whitelist,
            exclude_spans=rule_spans,
            protected_spans=protected_spans,
            doc_cache=_doc_spell_cache,
        ))
        typos = finding_sanitizer.sanitize_findings(raw_typos)
        for ty in typos:
            total_findings_count += 1
            typo_count += 1
            findings_to_insert.append(LanguageEditFinding(
                job_id=job_uuid,
                file_id=file_record.id,
                para_index=para_idx,
                start_offset=ty.start,
                end_offset=ty.end,
                rule_id=ty.rule_id,
                category="typo",
                severity=ty.severity,
                original_text=ty.original,
                suggestion=ty.suggestion,
                message=ty.message,
                autofixable=False,
                status="pending",
                source="typo",
            ))

        # Term-list highlights (separate category, no suggestion, view-only).
        # find_term_matches already dedupes overlapping spans across lists —
        # one finding per span, attribution via message.
        #
        # Decision D1 (LWW-NE Phase 2): when the workbook has already
        # emitted an actionable finding covering the same span in this
        # paragraph, suppress the view-only DB term highlight for that
        # occurrence. This avoids double-highlighting the same word with
        # a "Term" chip AND a "Spelling" chip. Term highlights for text
        # NOT covered by a workbook finding continue to fire so existing
        # customer-specific term lists remain visible.
        lww_ne_spans_in_para = {
            (fd.start, fd.end) for fd in found
            if fd.rule_id and fd.rule_id.startswith("LWW-NE-")
        }
        for tm in find_term_matches(text, compiled_term_lists):
            # D1 suppression: skip DB term highlight if a workbook LWW-NE
            # finding covers the exact same (start, end) span.
            if (tm["start"], tm["end"]) in lww_ne_spans_in_para:
                continue
            # Also skip when the term match falls inside a protected
            # span (URL, DOI, gene symbol, OR a ``"..."`` / ``“...”``
            # quoted passage). term_matcher doesn't honour
            # protected_spans natively, so we filter here.
            if any(tm["start"] < pe and tm["end"] > ps for ps, pe in protected_spans):
                continue
            # Term-matcher highlights are advisory by category: no
            # replacement proposed, the finding IS the list-membership
            # signal. The GET /findings serializer surfaces advisory=True
            # for category='term' so the frontend hides Accept/Edit and
            # the diff view (reviewer still has Highlight / Ignore).
            term_match_count += 1
            total_findings_count += 1
            if tm.get("also_in_list_names"):
                also = ", ".join(tm["also_in_list_names"])
                msg = f"Term from list: {tm['term_list_name']} (also in: {also})"
            else:
                msg = f"Term from list: {tm['term_list_name']}"
            findings_to_insert.append(LanguageEditFinding(
                job_id=job_uuid,
                file_id=file_record.id,
                para_index=para_idx,
                start_offset=tm["start"],
                end_offset=tm["end"],
                rule_id=f"term:{tm['term_list_id']}" + (f":{tm['term_id']}" if tm['term_id'] else ""),
                category="term",
                severity="info",
                original_text=tm["matched_text"],
                suggestion=tm["matched_text"],  # view-only, no replacement proposed
                message=msg,
                autofixable=False,
                status="pending",
                source="term",
                term_list_id=tm["term_list_id"],
            ))

    if findings_to_insert:
        db.bulk_save_objects(findings_to_insert)

    # Attribute spell-check work to the doc-wide dedupe cache. On a large
    # medical chapter, the user-visible slowdown on close used to be
    # pyspellchecker's ``candidates()`` firing per-paragraph for every
    # unknown token even when the same surface had already been scored in
    # an earlier paragraph. ``unique_unknown_words`` is the ceiling on
    # candidates() calls — if the two numbers are roughly equal we are
    # getting the dedupe we expect; if candidates_calls is significantly
    # larger, the cache is being bypassed somewhere.
    _spell_stats = _doc_spell_cache.get("stats", {}) or {}
    logger.info(
        "langedit analyze.spell file=%s job=%s paragraphs=%d typo_findings=%d "
        "unique_unknown=%d candidates_calls=%d mw_verify_calls=%d per_para_loop=%.2fs",
        file_record.id, job_uuid, len(paragraphs), typo_count,
        len(_spell_stats.get("unique_unknown_words", set()) or set()),
        _spell_stats.get("candidates_calls", 0),
        _spell_stats.get("mw_verify_calls", 0),
        time.perf_counter() - _t_per_para_loop,
    )

    job.total_findings = total_findings_count
    db.commit()
    logger.info(
        "langedit analyze file=%s job=%s cache=miss paragraphs=%d findings=%d total=%.2fs",
        file_record.id, job_uuid, len(paragraphs), total_findings_count,
        time.perf_counter() - t_analyze,
    )

    return {
        "ok": True,
        "cached": False,
        "job_id": job_uuid,
        "total_findings": total_findings_count,
        "rule_findings": total_findings_count - term_match_count - typo_count,
        "term_matches": term_match_count,
        "typo_matches": typo_count,
        "spell_check_available": spell_checker is not None,
        "term_lists_applied": [{"id": cl.list_id, "name": cl.list_name} for cl in compiled_term_lists],
        "file_name": file_record.filename,
    }


# ─── Background (Celery) analyze: enqueue + status ──────────────────
#
# These two endpoints power the "Automatic Spell Check on File Close"
# flow. The sync /analyze above has always been fast enough for the
# mount-time load (cache warms up quickly, GET /findings is sub-100ms
# thereafter), but requiring the reviewer to WAIT minutes on close
# while the engine re-runs after a save was unacceptable for large
# medical chapters. The async path lets the user close immediately
# and get notified when the background pass finishes — the engine
# itself is unchanged (same code path, same cache, same dedupe), so
# findings are byte-for-byte identical with the sync endpoint.
#
# Status is persisted in Redis rather than the DB because:
#   * The payload is a few hundred bytes per job, keyed by a UUID the
#     client already holds.
#   * TTL (24h) naturally reaps old notifications without a cron.
#   * The existing Celery infra (``run_epub_validation_task``) already
#     uses the same per-task Redis status pattern.


_BG_REDIS_TTL_SECONDS = 86400  # 24h — survives overnight review sessions


def _bg_redis_client():
    """Return a Redis client bound to the app's configured ``REDIS_URL``
    (``cms_redis`` in Docker, ``localhost`` for local dev). Lazy so a
    missing ``redis`` package doesn't poison import of the router."""
    import redis as _redis_lib
    from app.core.config import get_settings as _get_settings
    _settings = _get_settings()
    return _redis_lib.from_url(
        getattr(_settings, "REDIS_URL", "redis://redis:6379/0")
    )


# ─── Spell-Check-Only endpoint ──────────────────────────────────────
#
# Powers the Language Review close dialog's "Review Findings" button.
# The dialog's intent is to let the reviewer pass the file to the
# spelling pipeline ONLY — grammar / sentence / abbreviations / term
# highlights / hyphenation rules are all skipped, and the right panel
# shows only typo findings. The full ``/analyze`` endpoint remains
# the mount-time entry point and is untouched.
#
# The pipeline matches the Spell Check tab's path exactly: same
# ``spell_check.spell_check_paragraph`` call, same whitelist builder,
# same document-wide dedupe cache, same MW circuit breaker. The only
# differences from the full analyze are:
#   * ``engine.analyze`` is NOT called → no rule findings
#   * ``find_term_matches`` is NOT called → no term highlights
#   * abbreviation document-state is NOT built → cold start saves
#     the ~97s build_document_state call on large manuscripts
#   * basic_grammar document-state is NOT built
#
# Cache key uses a distinct ``rules_hash`` marker so the spell-only
# result does not shadow a full analyze (and vice versa) — both can
# live in the DB simultaneously, keyed by (file, content, rules_hash).


_SPELL_ONLY_RULES_MARKER = "spell_only:v1"


def _spell_only_rules_hash(
    document_variant: str,
    variant_to_canonical: dict,
    term_list_ids: Iterable,
) -> str:
    """Rules-hash for the spell-only pipeline. The analyze cache keys
    on ``(file_id, content_hash, rules_hash)``; this marker keeps the
    spell-only pool separate from the full-analyze pool so one does
    not accidentally serve the other's rows."""
    import hashlib as _hashlib
    import json as _json
    blob = _json.dumps(
        {
            "mode": _SPELL_ONLY_RULES_MARKER,
            "document_variant": document_variant,
            "variant_to_canonical": variant_to_canonical,
            "term_list_ids": sorted(set(term_list_ids)),
        },
        sort_keys=True,
        default=str,
    )
    return _hashlib.sha256(blob.encode("utf-8")).hexdigest()


@router.post("/files/{file_id}/language-edit/spell-check-only")
def start_spell_check_only(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Run only the pyspellchecker + Merriam-Webster typo pass against
    the file and persist the resulting typo findings. Returns the same
    response envelope as ``/analyze`` so the frontend reuses its
    findings-fetch path, but ``rule_findings`` / ``term_matches`` are
    always zero.

    Caching is honoured — a second call for the same
    (file, content_hash, spell_rules_hash) returns the existing job
    row instead of re-running the spell-check pass."""
    import datetime as _dt
    import uuid as _uuid

    _require_language_user(current_user)
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail=f"File ID {file_id} not found.")
    wf_access.ensure_can_write_file(db, current_user, file_record)

    _resolved_source = _resolve_file_path(file_record.path or "")
    if not _resolved_source:
        raise HTTPException(status_code=400, detail="Target file does not exist on disk.")
    if not file_record.filename.endswith(".docx"):
        raise HTTPException(
            status_code=400,
            detail="Spell check is only supported for .docx files.",
        )

    project_rules_cfg = get_project_language_rules(db, project_id=file_record.project_id)
    document_variant = _resolve_document_variant(project_rules_cfg)
    variant_to_canonical = project_rules_cfg.get("variant_to_canonical", {}) or {}

    # Compiled term lists feed the spell-check whitelist (project
    # terms are never typos). We don't EMIT term-match findings here;
    # the list contents just prevent false-positive typo findings on
    # client glossary vocabulary.
    from app.processing.language_editing.term_matcher import build_matcher_for_project
    compiled_term_lists = build_matcher_for_project(db, project_id=file_record.project_id)

    _assigned_term_list_ids: set = set()
    try:
        from app.domains.term_lists.models import ProjectTermList
        _assigned_term_list_ids = {
            pt.term_list_id for pt in
            db.query(ProjectTermList)
              .filter(ProjectTermList.project_id == file_record.project_id)
              .all()
        }
    except Exception:
        logger.exception("spell_check_only: term list resolution failed; continuing without.")

    t_total = time.perf_counter()
    try:
        content_hash = _sha256_of_file(_resolved_source)
    except OSError as exc:
        logger.error("spell_check_only: hash failed: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to read target DOCX file.")
    rules_hash = _spell_only_rules_hash(
        document_variant, variant_to_canonical, _assigned_term_list_ids,
    )

    _acquire_file_analysis_lock(db, file_record.id)

    cached = (
        db.query(LanguageEditJob)
        .filter(
            LanguageEditJob.file_id == file_record.id,
            LanguageEditJob.content_hash == content_hash,
            LanguageEditJob.rules_hash == rules_hash,
            LanguageEditJob.status.in_(("in_review", "completed")),
        )
        .order_by(LanguageEditJob.created_at.desc())
        .first()
    )
    if cached is not None:
        logger.info(
            "langedit spell-only file=%s job=%s cache=hit total=%.2fs",
            file_record.id, cached.job_id, time.perf_counter() - t_total,
        )
        return _cached_job_response(
            db, cached, file_record, compiled_term_lists,
            spell_check.SpellChecker is not None,
        )

    # Build the spell-check whitelist. Mirrors the sync endpoint's
    # inputs exactly so the two pipelines agree about what counts as
    # a typo. If a word is suppressed by the full analyze, it must be
    # suppressed here too.
    try:
        from app.processing.manuscript_core.data.uk_us_pairs import UK_US_PAIRS  # type: ignore
    except Exception:
        UK_US_PAIRS = []  # type: ignore
    term_vocab: list[str] = []
    for cl in compiled_term_lists:
        lookup = getattr(cl, "term_lookup", None)
        if isinstance(lookup, dict):
            term_vocab.extend(lookup.keys())

    custom_dict_words = custom_dict.load_all_custom_dicts()

    from app.processing.language_editing import medical_terms as _medical_terms
    try:
        medical_whitelist = _medical_terms.preferred_terms()
    except Exception as exc:
        logger.warning("spell_check_only: medical whitelist unavailable: %s", exc)
        medical_whitelist = frozenset()

    from app.processing.language_editing import uk_us_spelling as _uk_us
    try:
        uk_us_whitelist = _uk_us.preferred_terms_for(document_variant)
        uk_us_common = _uk_us._common_spellings_lc()
        uk_us_protected = _uk_us.protected_phrases()
    except Exception as exc:
        logger.warning("spell_check_only: uk_us whitelist unavailable: %s", exc)
        uk_us_whitelist = frozenset()
        uk_us_common = frozenset()
        uk_us_protected = []

    spell_whitelist = spell_check.build_whitelist(
        variant_to_canonical=variant_to_canonical,
        uk_us_pairs=UK_US_PAIRS,
        term_vocabulary=term_vocab,
        extras=(
            list(custom_dict_words)
            + list(medical_whitelist)
            + list(uk_us_whitelist)
            + list(uk_us_common)
            + uk_us_protected
        ),
    )

    spell_checker = spell_check.get_spell_checker(custom_dict_words)
    if spell_checker is None:
        raise HTTPException(
            status_code=503,
            detail="Spell checker library is not available on this server.",
        )

    try:
        doc_obj, paragraphs = docx_io.read_paragraphs(_resolved_source)
    except Exception as exc:
        logger.error("spell_check_only: failed to read DOCX at %s: %s", _resolved_source, exc)
        raise HTTPException(status_code=500, detail="Failed to read target DOCX file.")
    try:
        para_roles = docx_io.classify_paragraphs(doc_obj)
    except Exception as exc:
        logger.warning("spell_check_only: classify_paragraphs failed: %s", exc)
        para_roles = {}

    dash_profile = project_rules_cfg.get("dash_profile") or "all"

    job_uuid = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d%H%M%S_") + str(_uuid.uuid4())[:8]
    job = LanguageEditJob(
        job_id=job_uuid,
        file_id=file_record.id,
        project_id=file_record.project_id,
        status="in_review",
        total_findings=0,
        content_hash=content_hash,
        rules_hash=rules_hash,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        winner = (
            db.query(LanguageEditJob)
            .filter(
                LanguageEditJob.file_id == file_record.id,
                LanguageEditJob.content_hash == content_hash,
                LanguageEditJob.rules_hash == rules_hash,
            )
            .order_by(LanguageEditJob.created_at.desc())
            .first()
        )
        if winner is not None:
            return _cached_job_response(
                db, winner, file_record, compiled_term_lists,
                spell_check.SpellChecker is not None,
            )
        raise

    _EXCLUDED_ROLES = {"heading", "title", "reference", "caption", "extract"}
    _EXCLUDED_REGION_FLAGS = (
        "in_table", "in_figure", "in_abstract", "in_epigraph", "in_src",
        "in_extract", "in_references",
    )

    def _is_excluded_paragraph(idx: int) -> bool:
        roles = (para_roles or {}).get(idx) or {}
        if roles.get("role") in _EXCLUDED_ROLES:
            return True
        return any(roles.get(flag) for flag in _EXCLUDED_REGION_FLAGS)

    _doc_spell_cache = spell_check.new_document_cache()
    typo_count = 0
    findings_to_insert: list[LanguageEditFinding] = []
    _t_loop = time.perf_counter()

    # Inner import matches the sync endpoint's convention — these two
    # modules are only needed on an actual engine pass, so we don't
    # pay the import cost for cache-hit callers.
    from app.processing.language_editing import hyphen_dash as _hyphen_dash

    for para_idx, text in paragraphs:
        if _is_excluded_paragraph(para_idx):
            continue
        # Protected spans: workbook-protected shapes (COVID-19, DOIs,
        # ISBNs, gene symbols) plus quoted-text runs. Same calls the
        # full analyze makes so the two pipelines agree on which spans
        # to skip.
        try:
            protected_spans = _hyphen_dash.build_protected_spans(
                text, dash_profile=dash_profile,
            )
        except Exception:
            protected_spans = []
        try:
            quoted_spans = engine.build_quoted_text_spans(text)
            if quoted_spans:
                merged = sorted(list(protected_spans) + quoted_spans)
                dedup: list[tuple[int, int]] = []
                for s, e in merged:
                    if dedup and s <= dedup[-1][1]:
                        dedup[-1] = (dedup[-1][0], max(dedup[-1][1], e))
                    else:
                        dedup.append((s, e))
                protected_spans = dedup
        except Exception:
            logger.exception(
                "spell_check_only: quoted-text spans failed for para %s", para_idx,
            )

        raw_typos = list(spell_check.spell_check_paragraph(
            text, spell_checker,
            whitelist=spell_whitelist,
            exclude_spans=[],  # no rule findings in this mode → no spans to dedup against
            protected_spans=protected_spans,
            doc_cache=_doc_spell_cache,
        ))
        # Same shared structural FP guard as the full-analyze path.
        for ty in finding_sanitizer.sanitize_findings(raw_typos):
            typo_count += 1
            findings_to_insert.append(LanguageEditFinding(
                job_id=job_uuid,
                file_id=file_record.id,
                para_index=para_idx,
                start_offset=ty.start,
                end_offset=ty.end,
                rule_id=ty.rule_id,
                category="typo",
                severity=ty.severity,
                original_text=ty.original,
                suggestion=ty.suggestion,
                message=ty.message,
                autofixable=False,
                status="pending",
                source="typo",
                alt_suggestions=list(getattr(ty, "alt_suggestions", []) or []) or None,
            ))

    if findings_to_insert:
        db.bulk_save_objects(findings_to_insert)

    _spell_stats = _doc_spell_cache.get("stats", {}) or {}
    logger.info(
        "langedit spell-only file=%s job=%s paragraphs=%d typo_findings=%d "
        "unique_unknown=%d candidates_calls=%d mw_verify_calls=%d loop=%.2fs",
        file_record.id, job_uuid, len(paragraphs), typo_count,
        len(_spell_stats.get("unique_unknown_words", set()) or set()),
        _spell_stats.get("candidates_calls", 0),
        _spell_stats.get("mw_verify_calls", 0),
        time.perf_counter() - _t_loop,
    )

    job.total_findings = typo_count
    db.commit()

    logger.info(
        "langedit spell-only file=%s job=%s cache=miss paragraphs=%d typos=%d total=%.2fs",
        file_record.id, job_uuid, len(paragraphs), typo_count,
        time.perf_counter() - t_total,
    )

    return {
        "ok": True,
        "cached": False,
        "job_id": job_uuid,
        "total_findings": typo_count,
        "rule_findings": 0,
        "term_matches": 0,
        "typo_matches": typo_count,
        "spell_check_available": True,
        "term_lists_applied": [],
        "file_name": file_record.filename,
    }


@router.post("/files/{file_id}/language-edit/enqueue-analyze")
def enqueue_language_edit_analysis(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Enqueue a background spell-check analyze job for ``file_id``.

    Returns a ``bg_token`` the client stores and polls. The actual
    engine runs inside a Celery worker (see
    ``app.core.worker.run_language_edit_analysis_bg``). This endpoint
    itself only does the auth + file lookup + Redis stamp + task
    dispatch — it returns in a few hundred milliseconds regardless of
    document size, so the user's Close click is never blocked.

    Idempotent for the duration of a Redis TTL window: a client
    that reloads can re-call this and get the same running job back
    (keyed by content hash through the sync endpoint's cache on the
    worker side — duplicate enqueues can't produce duplicate work).
    """
    import json as _json
    import uuid as _uuid

    _require_language_user(current_user)
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail=f"File ID {file_id} not found.")
    wf_access.ensure_can_write_file(db, current_user, file_record)

    _resolved = _resolve_file_path(file_record.path or "")
    if not _resolved:
        raise HTTPException(status_code=400, detail="Target file does not exist on disk.")
    if not file_record.filename.endswith(".docx"):
        raise HTTPException(
            status_code=400,
            detail="Language Editing is only supported for .docx files.",
        )

    bg_token = _uuid.uuid4().hex

    # Grab enough context to render the notification card without the
    # frontend needing a second round trip (filename, parent chapter,
    # project) — all cheap single-row lookups.
    chapter_id = getattr(file_record, "chapter_id", None)

    initial_payload = {
        "bg_token": bg_token,
        "status": "queued",
        "file_id": file_record.id,
        "project_id": file_record.project_id,
        "chapter_id": chapter_id,
        "file_name": file_record.filename,
        "queued_at": datetime.datetime.utcnow().isoformat() + "Z",
    }

    try:
        _bg_redis_client().setex(
            f"langedit_bg:{bg_token}",
            _BG_REDIS_TTL_SECONDS,
            _json.dumps(initial_payload),
        )
    except Exception as exc:
        # Redis down → still let the user close, just surface the
        # failure so the client doesn't poll a token that will never
        # transition. Mirrors the "API failure must not block closing"
        # requirement: the sync fallback in the frontend covers this.
        logger.warning("Failed to stamp bg_token=%s in Redis: %s", bg_token, exc)
        raise HTTPException(
            status_code=503,
            detail="Background job queue is temporarily unavailable.",
        )

    try:
        from app.core.worker import run_language_edit_analysis_bg
        run_language_edit_analysis_bg.delay(file_record.id, bg_token, current_user.id)
    except Exception as exc:
        # Celery broker down → remove the queued stamp so the client
        # doesn't poll forever, then let the caller handle.
        logger.exception("Failed to dispatch bg analyze task for %s: %s", bg_token, exc)
        try:
            _bg_redis_client().delete(f"langedit_bg:{bg_token}")
        except Exception:
            pass
        raise HTTPException(
            status_code=503,
            detail="Background job queue is temporarily unavailable.",
        )

    return initial_payload


@router.get("/language-edit/jobs/bg/{bg_token}")
def get_background_analysis_status(
    bg_token: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Return the latest Redis-tracked status for a background job.

    Shape depends on the lifecycle phase:

      queued    → {status, file_id, project_id, chapter_id, file_name, queued_at}
      running   → the above + ``started_at``
      completed → the above + ``job_id`` (the real ``LanguageEditJob``
                  the Review Findings link navigates to),
                  ``total_findings``, ``typo_findings``, ``cached``,
                  ``completed_at``
      failed    → the above + ``error`` + ``completed_at``
      404       → no such bg_token OR Redis TTL expired

    404 is intentionally distinct from "failed" so the frontend can
    stop polling and quietly drop the entry from its local store.
    """
    import json as _json

    _require_language_user(current_user)
    try:
        raw = _bg_redis_client().get(f"langedit_bg:{bg_token}")
    except Exception as exc:
        logger.warning("Redis read failed for bg_token=%s: %s", bg_token, exc)
        raise HTTPException(status_code=503, detail="Status service unavailable.")

    if not raw:
        raise HTTPException(status_code=404, detail="Background job not found.")

    try:
        return _json.loads(raw)
    except Exception:
        logger.error("Corrupt Redis payload for bg_token=%s", bg_token)
        raise HTTPException(status_code=500, detail="Corrupt status payload.")


def _resolve_file_path(stored_path: str) -> Optional[str]:
    """Resolve a File row's ``path`` into something readable by the
    current process.

    Legacy DB rows carry absolute HOST paths of the form
    ``/Users/kavuthamapriya/cms_backend/runtime/data/uploads/...``
    because the analyze endpoint ran when the backend was configured
    with a host-side ``CMS_RUNTIME_ROOT``. After the switch to the
    containerised layout those paths don't exist inside the
    container — we have to remap them to the mounted locations.

    Resolution order (first match wins):

      1. The stored path exists as-is.
      2. ``{CMS_RUNTIME_ROOT}/...`` where ``CMS_RUNTIME_ROOT`` is the
         current env value (``/opt/cms_runtime`` in-container by
         default). We strip whatever host prefix the stored path
         carries up to the ``runtime/`` segment and prepend the
         current root.
      3. ``/app/data/runtime/data/uploads/<basename>`` — covers the
         ``./data:/app/data`` mount case where legacy uploads got
         stashed under a flat directory.

    Returns ``None`` when no candidate is accessible. Callers must
    handle this — the feature that depends on the file (first-def
    map, re-analysis) then degrades gracefully instead of raising.
    """
    if not stored_path:
        return None
    if os.path.exists(stored_path):
        return stored_path

    # Trim any leading host prefix up to the first ``runtime/`` or
    # ``uploads/`` segment and probe common container roots.
    norm = stored_path.replace("\\", "/")
    candidates: list[str] = []
    runtime_root = os.getenv("CMS_RUNTIME_ROOT", "/opt/cms_runtime")

    idx = norm.find("/runtime/")
    if idx >= 0:
        rel = norm[idx + len("/runtime/"):]
        # ``/opt/legacy_uploads`` is the docker-compose bind of
        # ``./runtime`` — covers the common case of a DB row created
        # when the backend ran outside the container.
        candidates.append(os.path.join("/opt/legacy_uploads", rel))
        candidates.append(os.path.join(runtime_root, rel))
        candidates.append(os.path.join("/app/data/runtime", rel))

    idx2 = norm.find("/data/uploads/")
    if idx2 >= 0:
        rel = norm[idx2 + len("/data/uploads/"):]
        candidates.append(os.path.join("/opt/legacy_uploads/data/uploads", rel))
        candidates.append(os.path.join(runtime_root, "data", "uploads", rel))
        candidates.append(os.path.join("/opt/cms_runtime/data/uploads", rel))
        candidates.append(os.path.join("/app/data/runtime/data/uploads", rel))
        # Flat-dir fallback for the legacy layout.
        candidates.append(os.path.join("/app/data/runtime/data/uploads", os.path.basename(rel)))

    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return None


# ─── Per-document context shared by the findings serializers ─────────
# GET findings / decide / restore / batch-decide each need the DOCX's
# paragraphs, paragraph roles, the engine→XHTML paragraph-index
# translator and the abbreviation document state. Previously four
# helpers each re-read and re-classified the DOCX and two of them
# rebuilt the abbreviation state, on EVERY request. The context is now
# built once and kept in a small per-process LRU keyed on the file's
# path + mtime + size, so it invalidates itself when the DOCX changes.


@dataclass
class _JobDocContext:
    paragraphs: list
    para_roles: dict
    idx_translator: dict
    _state: Any = None
    _state_error: Optional[BaseException] = None
    _state_built: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def abbr_state(self) -> dict:
        """``build_document_state(audience="general", min_uses=2)`` for the
        document, built lazily once. Re-raises the build error (callers
        already log and degrade)."""
        with self._lock:
            if not self._state_built:
                try:
                    self._state = abbreviations.build_document_state(
                        self.paragraphs, audience="general", min_uses=2,
                        para_roles=self.para_roles,
                    )
                except Exception as exc:  # noqa: BLE001 — surfaced to caller
                    self._state_error = exc
                self._state_built = True
            if self._state_error is not None:
                raise self._state_error
            return self._state


_DOC_CTX_CACHE: "OrderedDict[tuple, _JobDocContext]" = OrderedDict()
_DOC_CTX_CACHE_MAX = 16
_DOC_CTX_LOCK = threading.Lock()


def _get_doc_context(resolved_path: str) -> _JobDocContext:
    """Read + classify the DOCX once per (path, mtime, size). Raises on
    read failure (callers log and return their empty fallback)."""
    st = os.stat(resolved_path)
    key = (resolved_path, st.st_mtime_ns, st.st_size)
    with _DOC_CTX_LOCK:
        ctx = _DOC_CTX_CACHE.get(key)
        if ctx is not None:
            _DOC_CTX_CACHE.move_to_end(key)
            return ctx
    doc_obj, paragraphs = docx_io.read_paragraphs(resolved_path)
    try:
        para_roles = docx_io.classify_paragraphs(doc_obj)
    except Exception:
        para_roles = {}
    ctx = _JobDocContext(
        paragraphs=paragraphs,
        para_roles=para_roles,
        idx_translator=_build_body_para_index_translator(doc_obj),
    )
    with _DOC_CTX_LOCK:
        _DOC_CTX_CACHE[key] = ctx
        _DOC_CTX_CACHE.move_to_end(key)
        while len(_DOC_CTX_CACHE) > _DOC_CTX_CACHE_MAX:
            _DOC_CTX_CACHE.popitem(last=False)
    return ctx


def _job_doc_context(job: LanguageEditJob, db: Session, label: str) -> Optional[_JobDocContext]:
    """Resolve the job's DOCX and return its cached context, or None
    (after logging, prefixed with ``label``) when it can't be read."""
    file_record = db.query(models.File).filter(models.File.id == job.file_id).first()
    if not file_record:
        return None
    resolved = _resolve_file_path(file_record.path or "")
    if not resolved:
        logger.warning(
            "%s: DOCX unreachable from container (DB path=%r)", label, file_record.path,
        )
        return None
    try:
        return _get_doc_context(resolved)
    except Exception as exc:
        logger.warning("%s: read_paragraphs failed: %s", label, exc)
        return None


def _build_ambiguous_scan_map(
    job: LanguageEditJob,
    db: Session,
    findings: list[LanguageEditFinding],
) -> dict[int, list[dict]]:
    """Per-finding ``ambiguous_scan`` payload for AB07 rows whose
    reviewer has picked a canonical meaning.

    An AB07 finding stores the reviewer's chosen expansion in
    ``edited_text`` once Accept fires with a meaning selected (see the
    LanguageReview card flow). This helper reads each such finding,
    runs ``ambiguous_scan.scan_for_chosen_expansion`` across the whole
    manuscript, and returns a ``{finding_id: list-of-occurrences}`` map
    the serializer attaches as ``ambiguous_scan`` on the row.

    One DOCX read per request amortises the cost across every AB07
    finding in the job — mirrors ``_build_first_definition_map``. The
    scan respects the same exclusion predicate the AB re-analyse
    helper applies (``_EXCLUDED_ROLES`` + ``_EXCLUDED_REGION_FLAGS``)
    so headings / references / tables / abstract / extract / src are
    never surfaced.

    Returns an empty map when the DOCX cannot be read or there are no
    AB07 edits — the serializer then simply omits the field.
    """
    # Collect candidate findings before touching the filesystem — skip the
    # DOCX read entirely when no AB07 has been resolved yet.
    ab07_edited = [
        f for f in findings
        if f.rule_id == "AB07"
        and f.status == "edited"
        and (f.edited_text or "").strip()
    ]
    if not ab07_edited:
        return {}

    ctx = _job_doc_context(job, db, "ambiguous-scan")
    if ctx is None:
        return {}
    paragraphs = ctx.paragraphs
    para_roles = ctx.para_roles

    excluded_roles = {"heading", "title", "reference", "caption", "extract"}
    excluded_flags = (
        "in_table", "in_figure", "in_abstract", "in_epigraph", "in_src",
        "in_extract", "in_references",
    )

    def _skip(pi: int) -> bool:
        roles = (para_roles or {}).get(pi) or {}
        if roles.get("role") in excluded_roles:
            return True
        return any(roles.get(flag) for flag in excluded_flags)

    out: dict[int, list[dict]] = {}
    for f in ab07_edited:
        abbr = abbreviations_metadata.extract_abbreviation(
            f.rule_id, f.original_text, f.suggestion,
        )
        if not abbr:
            continue
        # ``alt_suggestions`` carries every candidate meaning the engine
        # offered at analyse time. The chosen one lives in ``edited_text``;
        # the rest are passed as ``other_expansions`` so matches of
        # different possible meanings are flagged as inconsistent rather
        # than silently included.
        candidates = list(f.alt_suggestions or [])
        other = [c for c in candidates if (c or "").strip().lower()
                 != (f.edited_text or "").strip().lower()]
        try:
            hits = ambiguous_scan.scan_for_chosen_expansion(
                paragraphs,
                abbreviation=abbr,
                chosen_expansion=f.edited_text or "",
                other_expansions=other,
                skip_para=_skip,
            )
        except Exception as exc:
            logger.warning("ambiguous-scan: scan failed for finding %s: %s", f.id, exc)
            continue
        if hits:
            out[f.id] = hits
    return out


def _build_para_index_translator_for_job(
    job: LanguageEditJob, db: Session,
) -> dict[int, int]:
    """Convenience helper: resolve the job's DOCX, read it, and build
    the engine→XHTML paragraph-index translator.

    Mirrors the lookup ``_build_first_definition_map`` performs (file
    record → resolved path → docx Document) so a single translator can
    be reused by both the finding serializer and the reference-location
    map builders without each path re-reading the DOCX. Returns ``{}``
    on any failure — the caller falls back to identity mapping which is
    safe for documents without nested-paragraph divergence.
    """
    ctx = _job_doc_context(job, db, f"para-idx translator (job {job.job_id})")
    if ctx is None:
        return {}
    return ctx.idx_translator


def _build_body_para_index_translator(doc_obj) -> dict[int, int]:
    """Build a ``docx_io.read_paragraphs`` index → ``docx_to_xhtml_runs``
    ``data-para-idx`` index translator.

    ``read_paragraphs`` enumerates ``doc.paragraphs`` which returns ONLY
    top-level ``<w:p>`` elements in the body. ``docx_to_xhtml_runs``
    stamps every ``<p>`` element with ``data-para-idx`` built from
    ``doc.element.body.iter(w:p)`` — this enumeration ALSO includes
    ``<w:p>`` nested inside tables and SDTs. For documents without
    tables / SDTs the two numbering systems coincide; for Jensen-style
    manuscripts (which embed vignette tables partway through) they
    diverge from the first table onwards.

    Without this translation the frontend's reference-highlight plugin
    walks the ProseMirror doc for a block whose ``paraIdx`` matches
    ``first_definition.para_index`` — if the two numbering systems
    diverge, the plugin lands on the WRONG paragraph and paints the
    amber highlight over unrelated text (QA regression: "scroll works,
    highlight on wrong phrase").

    The translator maps each engine paragraph index to the corresponding
    body-iter index by comparing the underlying ``<w:p>`` element.
    Falls back to identity when the element can't be resolved — safe for
    the simple-doc common case.
    """
    try:
        from docx.oxml.ns import qn
    except Exception:
        return {}
    try:
        body_index: dict = {}
        for idx, p_elem in enumerate(doc_obj.element.body.iter(qn("w:p"))):
            body_index[p_elem] = idx
        out: dict[int, int] = {}
        top_level = list(doc_obj.paragraphs)
        for engine_idx, para in enumerate(top_level):
            try:
                elem = para._element
            except AttributeError:
                continue
            xhtml_idx = body_index.get(elem)
            if xhtml_idx is not None:
                out[engine_idx] = xhtml_idx
        return out
    except Exception as exc:
        logger.warning("para-idx translator build failed: %s", exc)
        return {}


def _build_first_definition_map(job: LanguageEditJob, db: Session) -> dict[str, dict]:
    """Per-abbreviation first-definition lookup, computed once per
    GET/decide response so the serializer can attach a reference
    occurrence to AB04 (repeated definition) findings.

    Honors the engine's existing scope rules — the state build is
    exactly the one ``build_document_state`` uses, so document regions
    the router excludes (references, extract, abstract, src, etc.)
    stay excluded here too. Returns an empty map when the DOCX can't
    be read; the serializer then just omits the reference field.

    ``para_index`` is translated to the body-iter numbering so the
    frontend's reference-highlight plugin (which indexes paragraphs by
    the XHTML's ``data-para-idx`` attribute, built from
    ``body.iter(w:p)``) can find the right block. See
    ``_build_body_para_index_translator`` for the full reasoning.

    Returned shape per abbreviation:

        {
          "para_index":    int,   # XHTML data-para-idx (body-iter)
          "start_offset":  int,
          "end_offset":    int,
          "text":          str,   # exact surface in the document
          "kind":          str,   # e.g. "exp_paren_abbr"
        }
    """
    ctx = _job_doc_context(job, db, "first-def map")
    if ctx is None:
        return {}
    try:
        state = ctx.abbr_state()
    except Exception as exc:
        logger.warning("first-def map: state build failed: %s", exc)
        return {}
    idx_translator = ctx.idx_translator
    out: dict[str, dict] = {}
    for abbr, s in state.items():
        if not s.definitions:
            continue
        pi, start, end, surface, kind = s.definitions[0]
        xhtml_pi = idx_translator.get(int(pi), int(pi))
        out[abbr] = {
            "para_index": int(xhtml_pi),
            "start_offset": int(start),
            "end_offset": int(end),
            "text": surface,
            "kind": kind,
        }
    return out


def _build_ab03_pair_map(job: LanguageEditJob, db: Session) -> dict[str, dict]:
    """Per-abbreviation (first-abbr-use, first-definition) pair lookup
    for AB03 findings — populated only when the definition comes AFTER
    an earlier bare-abbreviation use (the exact condition AB03 fires on).

    The serializer attaches each side of the pair as a
    ``related_occurrence`` reference on the OPPOSITE AB03 finding, so
    both sides of the "move the definition to first use" move stay
    visible on a single card: the reviewer sees the premature use AND
    the later definition without scrolling the editor.

    Shape per abbreviation:

        {
          "first_use":   {"para_index": int, "start_offset": int,
                          "end_offset": int, "text": str},
          "definition":  {"para_index": int, "start_offset": int,
                          "end_offset": int, "text": str,
                          "kind": str},
        }

    Only abbreviations with ``first_abbr < first_def`` appear — matches
    the engine's AB03 guard exactly, so this helper never implies AB03
    where the engine won't emit it. Reuses ``build_document_state`` so
    the same region exclusions apply (references / abstract / tables /
    figures / extracts stay out).

    Returns an empty map when the DOCX can't be read; the serializer
    then simply omits ``related_occurrence`` and each AB03 card still
    renders as before.
    """
    ctx = _job_doc_context(job, db, "ab03 pair map")
    if ctx is None:
        return {}
    try:
        state = ctx.abbr_state()
    except Exception as exc:
        logger.warning("ab03 pair map: state build failed: %s", exc)
        return {}
    paragraphs = ctx.paragraphs
    idx_translator = ctx.idx_translator
    # Map engine para_idx -> text so the first-use surface resolver
    # below finds the right paragraph buffer regardless of whether
    # ``paragraphs`` happens to be a flat list or a (idx, text) tuple
    # list (``read_paragraphs`` returns tuples — indexing by position
    # does not equal indexing by engine para_idx once filtered).
    para_text_by_engine_idx = {pi: txt for pi, txt in paragraphs}
    out: dict[str, dict] = {}
    for abbr, s in state.items():
        first_abbr = s.first_abbr_position()
        first_def = s.first_def_position()
        if not first_abbr or not first_def:
            continue
        fa_para, fa_s, fa_e = first_abbr
        fd_para, fd_s, fd_e, fd_surface, fd_kind = first_def
        if (fa_para, fa_s) >= (fd_para, fd_s):
            continue
        # Resolve the first-use surface text from the paragraph buffer
        # (the state only stores the span, not the surface for abbr
        # occurrences). Fall back to the abbreviation token if the
        # paragraph is unreachable for any reason.
        fa_text = abbr
        para_text = para_text_by_engine_idx.get(int(fa_para)) or ""
        if 0 <= fa_s < fa_e <= len(para_text):
            fa_text = para_text[fa_s:fa_e] or abbr
        # Translate both halves of the pair to the XHTML's data-para-idx
        # numbering so the frontend's scroll + highlight lands on the
        # right paragraphs even when nested table paragraphs have
        # shifted the two indexing systems apart.
        fa_xhtml = idx_translator.get(int(fa_para), int(fa_para))
        fd_xhtml = idx_translator.get(int(fd_para), int(fd_para))
        out[abbr] = {
            "first_use": {
                "para_index": int(fa_xhtml),
                "start_offset": int(fa_s),
                "end_offset": int(fa_e),
                "text": fa_text,
            },
            "definition": {
                "para_index": int(fd_xhtml),
                "start_offset": int(fd_s),
                "end_offset": int(fd_e),
                "text": fd_surface,
                "kind": fd_kind,
            },
        }
    return out


@router.get("/language-edit/jobs/{job_id}/findings")
def get_job_findings(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Returns findings and statistics for a given Language Edit job."""
    _require_language_user(current_user)
    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")

    findings = (
        db.query(LanguageEditFinding)
        .filter(LanguageEditFinding.job_id == job_id)
        .order_by(LanguageEditFinding.para_index, LanguageEditFinding.start_offset)
        .all()
    )

    # Defense-in-depth for the PU / CA false-positive gate (engine-side
    # module: ``pu_ca_validator``). The gate runs at emit time for every
    # new analyze, but Language-Edit findings are persisted to the DB —
    # rows from analyses run BEFORE the gate landed will still carry
    # identity shapes (``original_text == suggestion``) that surface as
    # ``PU-017 | ( | Ignore`` with nothing for the reviewer to Accept.
    # Drop those at display time so the UI never shows them even when
    # ``CACHE_VERSION`` hasn't yet invalidated the stale job (eg. the
    # user is viewing an existing job rather than re-triggering analyze).
    def _is_stale_pu_ca_identity(f: LanguageEditFinding) -> bool:
        rid = (f.rule_id or "")
        if not (rid.startswith("PU-") or rid.startswith("CA-")):
            return False
        return (f.original_text or "").strip() == (f.suggestion or "").strip()

    findings = [f for f in findings if not _is_stale_pu_ca_identity(f)]

    t0 = time.perf_counter()
    first_def_map = _build_first_definition_map(job, db)
    ambiguous_scan_map = _build_ambiguous_scan_map(job, db, findings)
    ab03_pair_map = _build_ab03_pair_map(job, db)
    idx_translator = _build_para_index_translator_for_job(job, db)
    logger.info(
        "langedit findings job=%s file=%s findings=%d context=%.2fs",
        job_id, job.file_id, len(findings), time.perf_counter() - t0,
    )

    return {
        "job": {
            "job_id": job.job_id,
            "file_id": job.file_id,
            "project_id": job.project_id,
            "status": job.status,
            "total_findings": job.total_findings,
            "accepted_count": job.accepted_count,
            "edited_count": job.edited_count,
            "rejected_count": job.rejected_count,
        },
        "findings": [
            _serialize_finding_row(
                f, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
            )
            for f in findings
        ],
    }


def _serialize_finding_row(
    f: LanguageEditFinding,
    first_def_map: Optional[dict[str, dict]] = None,
    ambiguous_scan_map: Optional[dict[int, list[dict]]] = None,
    ab03_pair_map: Optional[dict[str, dict]] = None,
    idx_translator: Optional[dict[int, int]] = None,
) -> dict:
    """Row-shape helper for the GET /findings serializer AND the
    decide endpoint's refreshed-findings bundle. Keeps the two paths
    emitting IDENTICAL shape so the frontend has a single model for
    a finding whether it arrives via list or decision response.

    ``ambiguous_scan_map`` is populated only for AB07 rows whose
    reviewer has picked a canonical meaning (see
    ``_build_ambiguous_scan_map``). ``None`` / omitted keeps the row
    shape identical to the legacy response — the field is left absent
    for every non-AB07 finding and for AB07 findings that have no
    chosen meaning yet.

    ``ab03_pair_map`` attaches a ``related_occurrence`` reference to
    each AB03 finding pointing at the OTHER side of the pair (the
    premature first use OR the later definition the move targets), so
    both sides stay visible on a single card. Omitted / ``None`` leaves
    the field absent on every row — same shape as before.

    ``idx_translator`` maps the engine's stored ``para_index`` (from
    ``enumerate(doc.paragraphs)`` — top-level only) to the XHTML's
    ``data-para-idx`` numbering (from ``body.iter(w:p)`` — includes
    nested paragraphs in tables / SDTs). Without this translation, the
    frontend's ``focusOccurrenceInEditor`` + OccurrenceHighlight scoring
    (which compares ``occ.para_index`` to each block's ``paraIdx``)
    picks the wrong paragraph when the two indexings diverge — causing
    the finding click and the First-Occurrence Reference click to
    collapse onto the same location. Identity fallback is safe for
    documents without any nested-paragraph divergence."""
    xhtml_para_idx = (idx_translator or {}).get(int(f.para_index), int(f.para_index))
    return {
        "id": f.id,
        "para_index": int(xhtml_para_idx),
        "start_offset": f.start_offset,
        "end_offset": f.end_offset,
        "rule_id": f.rule_id,
        "category": f.category,
        "severity": f.severity,
        "original_text": f.original_text,
        "suggestion": f.suggestion,
        "alt_suggestions": f.alt_suggestions or [],
        "message": f.message,
        "autofixable": f.autofixable,
        "status": f.status,
        "edited_text": f.edited_text,
        "reviewer": f.reviewer,
        "source": getattr(f, "source", "rule"),
        "term_list_id": getattr(f, "term_list_id", None),
        **abbreviations_metadata.enrich_finding(
            f.rule_id,
            f.original_text,
            f.suggestion,
            f.alt_suggestions or [],
        ),
        **abbreviations_metadata.grouping_fields_for(
            f.rule_id,
            f.original_text,
            f.suggestion,
        ),
        "advisory": engine.is_advisory_finding_row(
            f.rule_id, f.category, f.original_text or "", f.suggestion or "",
        ),
        "source_badge": (
            "LWW-NE"
            if isinstance(f.rule_id, str) and f.rule_id.startswith("LWW-NE-")
            else None
        ),
        "subcategory": (
            basic_grammar.subcategory_for(f.rule_id)
            or genus_species.subcategory_for(f.rule_id)
        ),
        "rule_subcategory": basic_grammar.rule_subcategory_for(f.rule_id),
        "editorial_hint": basic_grammar.rule_editorial_hint_for(f.rule_id),
        "decided_at": (
            f.decided_at.replace(tzinfo=datetime.timezone.utc).isoformat()
            if f.decided_at and f.decided_at.tzinfo is None
            else (f.decided_at.isoformat() if f.decided_at else None)
        ),
        "ignore_scope": getattr(f, "ignore_scope", None),
        "first_definition": _first_definition_for(f, first_def_map),
        "ambiguous_scan": (
            (ambiguous_scan_map or {}).get(f.id)
            if f.rule_id == "AB07" else None
        ),
        "related_occurrence": _related_occurrence_for(f, ab03_pair_map),
    }


def _related_occurrence_for(
    f: LanguageEditFinding, ab03_pair_map: Optional[dict[str, dict]],
) -> Optional[dict]:
    """Return the paired location to surface on an AB03 card.

    AB03 "Definition after use" emits a pair of findings: one on the
    bare-abbreviation surface at the premature first use, one on the
    later ``expansion (ABBR)`` pattern that should have come first.
    Reviewers routinely need both locations side-by-side to understand
    the move the rule is proposing — this helper returns the OTHER side
    of the pair for whichever finding is being serialized:

      * finding at the first-abbr-use span  → return the definition
      * finding at the definition span       → return the first-abbr-use

    Scope: AB03 only. Every other rule returns ``None`` so the field is
    absent on their rows (serializer passes it through ``asdict``-style
    so the key is still present, just with ``None`` payload).

    Returns ``None`` when the pair map is empty, the abbreviation can't
    be extracted, or the finding's own span matches NEITHER pair side —
    all three indicate a state mismatch and the safe fallback is to
    emit no reference.
    """
    if not ab03_pair_map or f.rule_id != "AB03":
        return None
    abbr = abbreviations_metadata.extract_abbreviation(
        f.rule_id, f.original_text or "", f.suggestion or "",
    )
    if not abbr:
        return None
    pair = ab03_pair_map.get(abbr)
    if not pair:
        return None
    first_use = pair.get("first_use") or {}
    definition = pair.get("definition") or {}
    own_pos = (f.para_index, f.start_offset, f.end_offset)
    fu_pos = (
        first_use.get("para_index"),
        first_use.get("start_offset"),
        first_use.get("end_offset"),
    )
    def_pos = (
        definition.get("para_index"),
        definition.get("start_offset"),
        definition.get("end_offset"),
    )
    if own_pos == fu_pos:
        # Finding is the premature first use — surface the later definition.
        return {
            "role": "definition",
            "para_index": definition["para_index"],
            "start_offset": definition["start_offset"],
            "end_offset": definition["end_offset"],
            "text": definition["text"],
        }
    if own_pos == def_pos:
        # Finding is the definition — surface the premature first use.
        return {
            "role": "first_use",
            "para_index": first_use["para_index"],
            "start_offset": first_use["start_offset"],
            "end_offset": first_use["end_offset"],
            "text": first_use["text"],
        }
    return None


def _first_definition_for(
    f: LanguageEditFinding, first_def_map: Optional[dict[str, dict]],
) -> Optional[dict]:
    """Return the first-in-document definition reference the frontend
    should display at the top of a repeated-occurrence AB card, or
    ``None`` for every other case.

    Scope: AB rules whose finding is a LATER occurrence of an
    abbreviation whose first use the author already defined — the
    reviewer needs the earlier definition visible for context:

      * AB02 — repeated expansion ("intensive care unit" after the
        document established ``intensive care unit (ICU)``). The
        engine anchors each AB02 against ``first_def[0]`` — the
        same per-abbreviation first-definition position this helper
        returns — so the reference row shows the exact definition
        the AB02 finding is a later occurrence of.
      * AB04 — repeated definition (``intensive care unit (ICU)``
        written a second time after the document established it).

    Rules excluded (and why):
      * AB01 IS the first use itself.
      * AB03 points to a premature abbreviation use whose definition
        is LATER in the document — a forward-reference is semantically
        opposite to "first occurrence" and would mislead the reviewer.
      * AB06 (inconsistent abbreviation) needs the first use of the
        PREFERRED form, not the first definition — different data,
        not available in ``first_def_map``.
      * AB12 (abstract-only definition) needs the abstract-specific
        definition position, not the general first definition.
      * Every other AB rule (AB05 single use, AB07 ambiguous, AB09
        apostrophe plural, AB10 article agreement, AB11 heading
        use, AB13 periods, AB14 title case, AB15 table/figure) has
        no "earlier definition" semantic.

    When no map was built (missing file, I/O error) or the finding's
    abbreviation couldn't be extracted, returns ``None`` — the UI
    then falls back to showing the group's own earliest item.

    Also returns ``None`` when the computed first definition's span
    exactly equals the finding's own span: that means THIS finding
    IS the first definition. For AB04 this guard shouldn't trigger
    under the current engine; for AB02 the spans can never match
    (AB02 is at the bare expansion, first definition is at the
    ``expansion (ABBR)`` surface) but the guard stays in place so
    the serializer is robust if state and findings fall out of
    sync."""
    _REFERENCE_RULES = {"AB02", "AB04"}
    if not first_def_map:
        return None
    if f.rule_id not in _REFERENCE_RULES:
        return None
    abbr = abbreviations_metadata.extract_abbreviation(
        f.rule_id, f.original_text or "", f.suggestion or "",
    )
    if not abbr:
        return None
    info = first_def_map.get(abbr)
    if not info:
        return None
    if (
        info.get("para_index") == f.para_index
        and info.get("start_offset") == f.start_offset
        and info.get("end_offset") == f.end_offset
    ):
        return None
    return {
        "para_index": info["para_index"],
        "start_offset": info["start_offset"],
        "end_offset": info["end_offset"],
        "text": info["text"],
    }


def _apply_patches_to_text(text: str, patches: list[tuple[int, int, str]]) -> str:
    """Apply (start, end, replacement) patches to ``text`` right-to-
    left so earlier offsets stay valid as we go. Patches whose spans
    fall outside ``text`` are skipped — defensive since the DOCX
    file on disk never changes between analyze and re-analyze, but a
    future edit elsewhere could invalidate offsets."""
    out = text
    for start, end, replacement in sorted(patches, key=lambda p: p[0], reverse=True):
        if 0 <= start <= end <= len(out):
            out = out[:start] + (replacement or "") + out[end:]
    return out


def _reanalyze_abbreviations_for_job(
    job: LanguageEditJob, db: Session
) -> Optional[list[LanguageEditFinding]]:
    """Rebuild the AB finding set for ``job`` after an Accept/Edit.

    Why: the review workflow lets a reviewer accept a first-use AB01
    (``intensive care unit`` → ``intensive care unit (ICU)``) and
    expects the panel to reflect the post-edit state — notably that
    subsequent AB01 findings on the same paragraph pattern are gone
    and that AB02 "repeated expansion" or other downstream AB rules
    are recomputed against the patched text. Running this on the
    live DOCX would overwrite the user's file; instead we apply
    accepted/edited AB patches to an in-memory virtual paragraph
    buffer and re-run the AB analyzer against that buffer.

    Guarantees:
      * Only AB01-AB17 findings are rewritten. DN01-32, LWW-NE,
        grammar, spelling, hyphenation, medical terms, term-matcher,
        and typo rows stay untouched.
      * Only PENDING AB findings are deleted. Decided rows (accepted,
        edited, rejected, highlighted) survive so the reviewer's
        decision history isn't wiped.
      * ALL prior decisions (Accept, Edit, Reject, Highlight)
        survive re-analysis — if a re-analysis would re-emit the
        same (para_index, rule_id, original_text) as an already-
        decided row, the new finding is suppressed. This covers two
        cases: (1) explicitly ignored findings must not silently
        come back, and (2) for AB rules where ``suggestion ==
        original_text`` (AB07 ambiguous abbreviations) a bulk
        Accept All leaves the virtual text unchanged, so the only
        thing stopping a duplicate pending row from being inserted
        is this suppression check.
      * New pending AB findings are inserted with virtual-text
        offsets (post-patch). The frontend's WysiwygEditor already
        applied each accepted replacement via ``replaceOccurrence()``,
        so its content IS the virtual text and the highlights
        line up.

    Returns the full list of findings for the job after rewrite, or
    ``None`` when the re-analysis can't run (missing file, I/O
    error) — in which case the caller falls back to leaving the
    pending set alone and the reviewer can trigger a full
    re-analysis via a new POST /analyze if they want the refresh.
    """
    file_record = db.query(models.File).filter(models.File.id == job.file_id).first()
    if not file_record or not file_record.path:
        return None
    resolved_path = _resolve_file_path(file_record.path)
    if not resolved_path:
        logger.warning(
            "reanalyze_ab: DOCX unreachable from container (DB path=%r)",
            file_record.path,
        )
        return None

    all_findings = (
        db.query(LanguageEditFinding)
        .filter(LanguageEditFinding.job_id == job.job_id)
        .all()
    )

    def _is_ab(f: LanguageEditFinding) -> bool:
        return bool(f.rule_id) and f.rule_id.startswith("AB")

    ab_accepted_or_edited = [
        f for f in all_findings if _is_ab(f) and f.status in ("accepted", "edited")
    ]
    ab_decided = [
        f for f in all_findings
        if _is_ab(f) and f.status in ("accepted", "edited", "rejected", "highlighted")
    ]

    # Build patch map keyed by paragraph. ``edited`` findings use the
    # reviewer's custom text; ``accepted`` findings use the rule's
    # suggestion. Both become (start, end, replacement) tuples.
    patches_by_para: dict[int, list[tuple[int, int, str]]] = {}
    for f in ab_accepted_or_edited:
        replacement = (
            f.edited_text if (f.status == "edited" and f.edited_text is not None)
            else (f.suggestion or "")
        )
        patches_by_para.setdefault(f.para_index, []).append(
            (f.start_offset, f.end_offset, replacement)
        )

    try:
        doc_ctx = _get_doc_context(resolved_path)
    except Exception as exc:
        logger.warning("reanalyze_ab: failed to read DOCX at %s: %s", resolved_path, exc)
        return None
    paragraphs = doc_ctx.paragraphs
    para_roles = doc_ctx.para_roles

    _EXCLUDED_ROLES = {"heading", "title", "reference", "caption", "extract"}
    _EXCLUDED_REGION_FLAGS = (
        "in_table", "in_figure", "in_abstract", "in_epigraph", "in_src",
        "in_extract", "in_references",
    )

    def _is_excluded(pi: int) -> bool:
        roles = (para_roles or {}).get(pi) or {}
        if roles.get("role") in _EXCLUDED_ROLES:
            return True
        return any(roles.get(flag) for flag in _EXCLUDED_REGION_FLAGS)

    # Build virtual paragraphs (original + patches) once.
    virtual_paragraphs: list[tuple[int, str]] = [
        (pi, _apply_patches_to_text(text, patches_by_para.get(pi, [])))
        for pi, text in paragraphs
    ]

    # Rebuild the AB document state over the virtual text so AB10
    # article-agreement, AB01/02 first-use tracking, and AB04/05
    # single-use counters reflect the post-edit document. Use
    # safe defaults — project-config-driven audience / min_uses
    # drifted could change results slightly, but the Accept/Edit
    # refresh is primarily a "did this accept remove the following
    # findings" check; exact min_uses alignment isn't load-bearing.
    try:
        abbr_state = abbreviations.build_document_state(
            virtual_paragraphs, audience="general", min_uses=2,
            para_roles=para_roles,
        )
    except Exception as exc:
        logger.warning("reanalyze_ab: failed to build doc state: %s", exc)
        abbr_state = {}

    # Suppression index: (para_index, rule_id, original_text) of EVERY
    # AB finding the reviewer has already acted on — accepted, edited,
    # rejected, or highlighted. Re-analysis must not resurrect any
    # decision the reviewer made.
    #
    # Why accepted/edited are here too: for rules whose replacement
    # genuinely changes the text (AB01, AB02, AB09, AB10, AB13, …)
    # the virtual-text patch alone keeps re-analysis from re-emitting
    # them at the same span. But AB07 ("ambiguous abbreviation — ask
    # the author") emits ``suggestion == original_text`` so a bulk
    # Accept All (which doesn't pick a meaning) leaves the virtual
    # text unchanged. Without suppression, re-analysis finds the same
    # AB07 span again and inserts a fresh pending row with a new id —
    # exactly the "accepted abbreviations reappear after Accept All"
    # bug. Belt-and-suspenders for the other AB rules; load-bearing
    # for AB07 and any other rule where ``suggestion == original_text``.
    suppressed_keys: set[tuple[int, str, str]] = {
        (f.para_index, f.rule_id, f.original_text)
        for f in ab_decided
    }
    # Second suppression bucket keyed by (rule_id, original_text) only.
    # Populated from findings the reviewer resolved with Ignore Always —
    # that scope must suppress every occurrence of the same rule+term,
    # not just the original paragraph. The ``ab_decided`` iterable is
    # already filtered by job + status; we further filter by
    # ``ignore_scope == 'always'`` so plain 'once' rejections keep their
    # existing per-paragraph scope.
    always_suppressed_keys: set[tuple[str, str]] = {
        (f.rule_id, f.original_text)
        for f in ab_decided
        if getattr(f, "ignore_scope", None) == "always"
    }

    # Produce the fresh pending-AB set from the virtual document.
    # Each entry is a tuple describing what SHOULD be in the DB after
    # the diff; we intentionally don't construct ORM rows yet because
    # most will match existing rows and we want to KEEP their ids.
    fresh: list[tuple[int, int, int, str, str, str, str, str, str, bool, list]] = []
    seen: set[tuple[int, int, int, str, str]] = set()
    for pi, v_text in virtual_paragraphs:
        if _is_excluded(pi):
            continue
        if not v_text:
            continue
        try:
            found = abbreviations.analyze_abbreviations(
                v_text, para_idx=pi,
                document_state=abbr_state, para_roles=para_roles,
            )
        except Exception as exc:
            logger.warning("reanalyze_ab: analyze failed at para %s: %s", pi, exc)
            continue
        for fd in found:
            if not fd.rule_id or not fd.rule_id.startswith("AB"):
                continue
            if (pi, fd.rule_id, fd.original) in suppressed_keys:
                continue
            if (fd.rule_id, fd.original) in always_suppressed_keys:
                continue
            dedup_key = (pi, fd.start, fd.end, fd.rule_id, fd.original)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            fresh.append((
                pi, fd.start, fd.end, fd.rule_id, fd.original,
                fd.suggestion or "", fd.message or "", fd.category, fd.severity,
                bool(fd.autofixable),
                list(getattr(fd, "alt_suggestions", []) or []),
            ))

    # Diff against currently-pending AB rows. The identity key is
    # (para_index, start_offset, end_offset, rule_id, original_text)
    # — the same five fields used for intra-run dedupe above. Matching
    # on these preserves the DB row and its id when a finding is
    # re-emitted unchanged, so the frontend's existing card id stays
    # valid across a re-analysis.
    #
    # This fix matters: the previous implementation deleted every
    # pending AB row on every Accept/Edit and bulk-inserted fresh
    # ones with new auto-increment ids. The result was that the
    # UI's event handlers, which close over ``f.id`` at render time,
    # pointed at ids that no longer existed — subsequent clicks on
    # OTHER cards resolved to ``POST /findings/{stale_id}/decide``
    # and the handler returned 404 ("Finding ID not found"), surfaced
    # to the reviewer as "Failed to save decision".
    existing_pending = (
        db.query(LanguageEditFinding)
        .filter(
            LanguageEditFinding.job_id == job.job_id,
            LanguageEditFinding.status == "pending",
            LanguageEditFinding.rule_id.like("AB%"),
        )
        .all()
    )
    existing_by_key: dict[tuple[int, int, int, str, str], LanguageEditFinding] = {}
    for row in existing_pending:
        key = (
            row.para_index, row.start_offset, row.end_offset,
            row.rule_id, row.original_text,
        )
        # If a duplicate ever snuck in previously, keep the first and
        # mark the rest for deletion (collision below).
        if key not in existing_by_key:
            existing_by_key[key] = row

    fresh_keys = {(f[0], f[1], f[2], f[3], f[4]) for f in fresh}

    # 1) Delete pending rows no longer produced by the analyzer.
    stale_ids = [
        row.id for key, row in existing_by_key.items()
        if key not in fresh_keys
    ]
    # Also delete duplicate pending rows (rows whose key matches an
    # earlier one we kept) so the set is truly keyed.
    seen_for_dup: set[tuple[int, int, int, str, str]] = set()
    for row in existing_pending:
        key = (row.para_index, row.start_offset, row.end_offset, row.rule_id, row.original_text)
        if key in seen_for_dup:
            stale_ids.append(row.id)
        else:
            seen_for_dup.add(key)
    if stale_ids:
        # Fetch the ORM rows first and delete each via ORM-level
        # ``db.delete(row)``. This works uniformly across backends /
        # sessions and sidesteps ``bulk .delete()`` edge cases where
        # stale instances in the session get re-inserted on commit.
        for row in (
            db.query(LanguageEditFinding)
            .filter(LanguageEditFinding.id.in_(stale_ids))
            .all()
        ):
            db.delete(row)

    # 2) Insert only brand-new rows (not matched by any existing row).
    #    Unchanged findings keep their original id → UI cards keep
    #    working across re-analyses.
    new_rows: list[LanguageEditFinding] = []
    for (pi, s, e, rid, orig, sug, msg, cat, sev, autofix, alts) in fresh:
        if (pi, s, e, rid, orig) in existing_by_key:
            # Matched. Optionally refresh mutable workbook fields so
            # a workbook update post-analyze is reflected without an
            # id change.
            row = existing_by_key[(pi, s, e, rid, orig)]
            if row.suggestion != sug:
                row.suggestion = sug
            if row.message != msg:
                row.message = msg
            if row.severity != sev:
                row.severity = sev
            if bool(row.autofixable) != autofix:
                row.autofixable = autofix
            desired_alts = list(alts) or None
            if (row.alt_suggestions or None) != desired_alts:
                row.alt_suggestions = desired_alts
            continue
        new_rows.append(LanguageEditFinding(
            job_id=job.job_id,
            file_id=job.file_id,
            para_index=pi,
            start_offset=s,
            end_offset=e,
            rule_id=rid,
            category=cat,
            severity=sev,
            original_text=orig,
            suggestion=sug,
            message=msg,
            autofixable=autofix,
            status="pending",
            source="rule",
            alt_suggestions=list(alts) or None,
        ))
    if new_rows:
        db.bulk_save_objects(new_rows)

    # Flush pending deletes / inserts so the COUNT below reflects the
    # actual post-rewrite row set rather than the pre-flush snapshot.
    db.flush()
    # Keep job.total_findings consistent with the new row count.
    job.total_findings = (
        db.query(LanguageEditFinding)
        .filter(LanguageEditFinding.job_id == job.job_id)
        .count()
    )
    db.commit()

    return (
        db.query(LanguageEditFinding)
        .filter(LanguageEditFinding.job_id == job.job_id)
        .order_by(LanguageEditFinding.para_index, LanguageEditFinding.start_offset)
        .all()
    )


def _ensure_not_locked_by_other(db: Session, user, file_id: Optional[int]) -> None:
    """Accept/edit decisions change the manuscript: refuse them while someone else holds the file (409)."""
    if not file_id:
        return
    from app import models as _models
    from app.domains.files import lock_service
    f = db.get(_models.File, file_id)
    if f is not None:
        lock_service.assert_editor_save_allowed(db, f, user)


@router.post("/language-edit/findings/{finding_id}/decide")
def decide_finding(
    finding_id: int,
    body: DecisionRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Updates editor decision (accepted, edited, rejected, highlighted) for a finding."""
    _require_language_user(current_user)
    finding = db.query(LanguageEditFinding).filter(LanguageEditFinding.id == finding_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail=f"Finding ID {finding_id} not found.")
    wf_access.ensure_can_write_file_id(db, current_user, finding.file_id)
    _ensure_not_locked_by_other(db, current_user, finding.file_id)

    if body.status not in ("accepted", "edited", "rejected", "highlighted"):
        raise HTTPException(status_code=400, detail="Invalid status. Must be accepted, edited, rejected, or highlighted.")

    # Validate ignore_scope when supplied — tolerated only on reject payloads.
    requested_scope: Optional[str] = None
    if body.status == "rejected":
        requested_scope = (body.ignore_scope or "once").strip().lower()
        if requested_scope not in ("once", "always"):
            raise HTTPException(
                status_code=400,
                detail="ignore_scope must be 'once' or 'always'.",
            )

    old_status = finding.status
    finding.status = body.status
    finding.edited_text = body.edited_text if body.status == "edited" else None
    finding.reviewer = (get_user_full_name(current_user) if current_user else None) or body.reviewer or "editor"
    finding.decided_at = datetime.datetime.now(datetime.timezone.utc)
    # Track the scope only for rejections; every other transition clears it
    # so a finding re-ignored as 'once' after a prior 'always' doesn't leak
    # the old semantic.
    finding.ignore_scope = requested_scope if body.status == "rejected" else None

    # Cascade for Ignore Always — flip every OTHER pending finding in this
    # job that shares (rule_id, original_text) to rejected / always. This is
    # what makes the "always" scope stick across siblings; the re-analyze
    # suppression (below) keeps it sticky across future re-analyses. 'once'
    # never cascades — the clicked row is the only row written.
    cascaded_ids: list[int] = []
    if body.status == "rejected" and requested_scope == "always" and finding.rule_id and finding.original_text:
        cascade_q = (
            db.query(LanguageEditFinding)
            .filter(
                LanguageEditFinding.job_id == finding.job_id,
                LanguageEditFinding.id != finding.id,
                LanguageEditFinding.rule_id == finding.rule_id,
                LanguageEditFinding.original_text == finding.original_text,
                LanguageEditFinding.status == "pending",
            )
        )
        for sibling in cascade_q.all():
            sibling.status = "rejected"
            sibling.edited_text = None
            sibling.reviewer = finding.reviewer
            sibling.decided_at = finding.decided_at
            sibling.ignore_scope = "always"
            cascaded_ids.append(sibling.id)

    # Update counters on parent job
    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == finding.job_id).first()
    if job:
        # Decrement old counter if replacing decision
        if old_status == "accepted":
            job.accepted_count = max(0, job.accepted_count - 1)
        elif old_status == "edited":
            job.edited_count = max(0, job.edited_count - 1)
        elif old_status == "rejected":
            job.rejected_count = max(0, job.rejected_count - 1)

        # Increment new counter
        if body.status == "accepted":
            job.accepted_count += 1
        elif body.status == "edited":
            job.edited_count += 1
        elif body.status == "rejected":
            job.rejected_count += 1

        # Cascade flipped N sibling pending rows to rejected — count them too.
        if cascaded_ids:
            job.rejected_count += len(cascaded_ids)

    db.commit()

    # AB Accept / Edit triggers an in-place re-analysis so grouped
    # occurrences reflect the post-edit document (requirement:
    # subsequent-use findings must update after the first-use
    # expansion is accepted). We only re-run AB rules — DN rules
    # and every other category stay as-is per scope. Re-analysis
    # replaces pending AB rows, preserves decided rows, suppresses
    # re-emission on previously rejected/highlighted spans, and
    # dedups within the new row set. See ``_reanalyze_abbreviations_for_job``.
    refreshed_rows: Optional[list[LanguageEditFinding]] = None
    if (
        job is not None
        and finding.rule_id
        and finding.rule_id.startswith("AB")
        and finding.status in ("accepted", "edited")
    ):
        try:
            refreshed_rows = _reanalyze_abbreviations_for_job(job, db)
        except Exception as exc:
            logger.exception("AB re-analysis after decide failed: %s", exc)
            refreshed_rows = None

    # Phase 5 — return a small re-analyze bundle so the frontend can
    # refresh counters + authoritative finding state without an extra
    # GET /findings round-trip after every decision. Additive: legacy
    # callers that only read ``ok`` / ``status`` keep working. When
    # re-analysis ran, the full refreshed findings list rides along
    # under ``findings`` so the grouped UI can replace its local
    # state without a second fetch (prevents stale cards and
    # duplicate occurrences).
    response: dict = {
        "ok": True,
        "finding_id": finding.id,
        "status": finding.status,
        "finding": {
            "id": finding.id,
            "status": finding.status,
            "edited_text": finding.edited_text,
            "reviewer": finding.reviewer,
            "decided_at": (
                finding.decided_at.replace(tzinfo=datetime.timezone.utc).isoformat()
                if finding.decided_at and finding.decided_at.tzinfo is None
                else (finding.decided_at.isoformat() if finding.decided_at else None)
            ),
            **abbreviations_metadata.enrich_finding(
                finding.rule_id,
                finding.original_text,
                finding.suggestion,
                finding.alt_suggestions or [],
            ),
        },
        "job": {
            "job_id": job.job_id,
            "total_findings": job.total_findings,
            "accepted_count": job.accepted_count,
            "edited_count": job.edited_count,
            "rejected_count": job.rejected_count,
        } if job else None,
    }
    if refreshed_rows is not None:
        # After AB Accept/Edit the definition map may have shifted;
        # rebuild once so the reference row attached to any AB04
        # finding in the refreshed bundle stays accurate.
        first_def_map = _build_first_definition_map(job, db) if job else {}
        ambiguous_scan_map = (
            _build_ambiguous_scan_map(job, db, refreshed_rows) if job else {}
        )
        ab03_pair_map = _build_ab03_pair_map(job, db) if job else {}
        idx_translator = _build_para_index_translator_for_job(job, db) if job else {}
        response["findings"] = [
            _serialize_finding_row(
                f, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
            )
            for f in refreshed_rows
        ]
        response["reanalyzed"] = True
    elif cascaded_ids and job is not None:
        # Ignore Always cascade — re-fetch the full job finding set so the
        # frontend can replace its local state in one shot (same contract
        # as the AB re-analyze path above). The cascaded rows already live
        # in the DB with their new status after the commit above.
        first_def_map = _build_first_definition_map(job, db)
        refreshed_all = (
            db.query(LanguageEditFinding)
            .filter(LanguageEditFinding.job_id == job.job_id)
            .order_by(LanguageEditFinding.para_index, LanguageEditFinding.start_offset)
            .all()
        )
        ambiguous_scan_map = _build_ambiguous_scan_map(job, db, refreshed_all)
        ab03_pair_map = _build_ab03_pair_map(job, db)
        idx_translator = _build_para_index_translator_for_job(job, db)
        response["findings"] = [
            _serialize_finding_row(
                f, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
            )
            for f in refreshed_all
        ]
        response["cascaded_ids"] = cascaded_ids
    # Expose the scope on the single-finding payload so the UI can style the
    # finding card (Once vs Always badge) without a second fetch.
    response["finding"]["ignore_scope"] = finding.ignore_scope
    return response


@router.post("/language-edit/findings/{finding_id}/restore")
def restore_finding(
    finding_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Restore an ignored finding back to the pending list.

    This endpoint is the undo for ``decide_finding('rejected', …)``
    ONLY. Highlighted-finding removal has its own dedicated endpoint
    (``/unhighlight``) with its own validation path — the two flows
    are intentionally separate so a bug in one can't surface via the
    other's error messages.

    Only ``rejected`` findings are accepted here. When the finding
    being restored was ignored with scope='always', every other
    finding in the same job that shares (rule_id, original_text)
    AND is also 'rejected' with scope='always' is restored too —
    the semantic partner to the decide-endpoint's always cascade.
    'once' restores affect a single row.

    Response mirrors decide_finding on shape so the frontend can
    reuse its atomic-replace flow (``findings`` payload when the
    restore affected more than just the clicked row).
    """
    _require_language_user(current_user)
    finding = db.query(LanguageEditFinding).filter(LanguageEditFinding.id == finding_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail=f"Finding ID {finding_id} not found.")
    wf_access.ensure_can_write_file_id(db, current_user, finding.file_id)

    # Accepted / edited findings come back too: the editor's Ctrl+Z took back the
    # text a decision from the findings tabs wrote (decisionHistory.ts), so the
    # finding must return to its tab.
    if finding.status in ("accepted", "edited"):
        job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == finding.job_id).first()
        if job is not None:
            if finding.status == "accepted":
                job.accepted_count = max(0, (job.accepted_count or 0) - 1)
            else:
                job.edited_count = max(0, (job.edited_count or 0) - 1)
        finding.status = "pending"
        finding.edited_text = None
        finding.reviewer = None
        finding.decided_at = None
        finding.ignore_scope = None
        db.commit()
        return {
            "ok": True,
            "finding_id": finding.id,
            "status": finding.status,
            "restored_ids": [finding.id],
            "cascade_scope": "once",
            "job": {
                "job_id": job.job_id,
                "total_findings": job.total_findings,
                "accepted_count": job.accepted_count,
                "edited_count": job.edited_count,
                "rejected_count": job.rejected_count,
            } if job else None,
        }

    if finding.status != "rejected":
        raise HTTPException(
            status_code=400,
            detail="Only ignored, accepted or edited findings can be restored.",
        )

    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == finding.job_id).first()
    was_always = (finding.ignore_scope or "").lower() == "always"

    restored_rows: list[LanguageEditFinding] = [finding]
    if was_always and finding.rule_id and finding.original_text:
        siblings = (
            db.query(LanguageEditFinding)
            .filter(
                LanguageEditFinding.job_id == finding.job_id,
                LanguageEditFinding.id != finding.id,
                LanguageEditFinding.rule_id == finding.rule_id,
                LanguageEditFinding.original_text == finding.original_text,
                LanguageEditFinding.status == "rejected",
                LanguageEditFinding.ignore_scope == "always",
            )
            .all()
        )
        restored_rows.extend(siblings)

    for row in restored_rows:
        row.status = "pending"
        row.edited_text = None
        row.reviewer = None
        row.decided_at = None
        row.ignore_scope = None

    if job is not None:
        job.rejected_count = max(0, job.rejected_count - len(restored_rows))

    db.commit()

    response: dict = {
        "ok": True,
        "finding_id": finding.id,
        "status": finding.status,
        "restored_ids": [row.id for row in restored_rows],
        "cascade_scope": "always" if was_always else "once",
        "job": {
            "job_id": job.job_id,
            "total_findings": job.total_findings,
            "accepted_count": job.accepted_count,
            "edited_count": job.edited_count,
            "rejected_count": job.rejected_count,
        } if job else None,
    }

    if len(restored_rows) > 1 and job is not None:
        # Return the full findings list for atomic client-side replace,
        # matching the decide_finding cascade response shape.
        first_def_map = _build_first_definition_map(job, db)
        refreshed_all = (
            db.query(LanguageEditFinding)
            .filter(LanguageEditFinding.job_id == job.job_id)
            .order_by(LanguageEditFinding.para_index, LanguageEditFinding.start_offset)
            .all()
        )
        ambiguous_scan_map = _build_ambiguous_scan_map(job, db, refreshed_all)
        ab03_pair_map = _build_ab03_pair_map(job, db)
        idx_translator = _build_para_index_translator_for_job(job, db)
        response["findings"] = [
            _serialize_finding_row(
                f, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
            )
            for f in refreshed_all
        ]
    else:
        # Single-row restore — compact payload matching the single-finding
        # decide shape so the UI can patch state in place.
        first_def_map = _build_first_definition_map(job, db) if job else {}
        ambiguous_scan_map = (
            _build_ambiguous_scan_map(job, db, [finding]) if job else {}
        )
        ab03_pair_map = _build_ab03_pair_map(job, db) if job else {}
        idx_translator = _build_para_index_translator_for_job(job, db) if job else {}
        response["finding"] = _serialize_finding_row(
            finding, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
        )
    return response


@router.post("/language-edit/findings/{finding_id}/unhighlight")
def unhighlight_finding(
    finding_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Remove a reviewer-applied highlight from a finding.

    Dedicated to the Highlighted Terms → Remove action. Reverses
    ``decide_finding('highlighted', …)`` — flips the finding's
    status from ``highlighted`` back to ``pending`` and clears the
    decision metadata (``reviewer`` / ``decided_at``) so the row is
    indistinguishable from a never-decided finding.

    Isolation guarantees:

      * ONLY accepts findings whose current status is ``highlighted``.
        Any other status raises 400 — this endpoint can't be used to
        restore an ignored row, accept a pending one, or otherwise
        shortcut a different decision path.
      * Never cascades across siblings. The ``ignore_scope`` /
        'always' semantic does not exist on highlighted rows, so one
        click removes exactly one highlight (requirement #4 / #7).
      * Never calls the ``restore_finding`` codepath, never reads
        the ``ignore_scope`` column, never emits the "Only ignored
        findings can be restored" error. Separation is guaranteed
        structurally, not by convention.
      * Does not touch document text, Track Changes markers, or any
        other finding in the job.

    Response mirrors the single-finding shape of ``decide_finding``
    and ``restore_finding`` so the frontend's atomic-replace flow
    keeps working without a second serializer path.
    """
    _require_language_user(current_user)
    finding = db.query(LanguageEditFinding).filter(LanguageEditFinding.id == finding_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail=f"Finding ID {finding_id} not found.")
    wf_access.ensure_can_write_file_id(db, current_user, finding.file_id)

    if finding.status != "highlighted":
        raise HTTPException(
            status_code=400,
            detail="Only highlighted findings can be removed via this endpoint.",
        )

    finding.status = "pending"
    finding.edited_text = None
    finding.reviewer = None
    finding.decided_at = None
    # ``ignore_scope`` is a rejected-only column but we clear it
    # defensively so no stale value survives if a future migration
    # populates it for a non-rejected row.
    finding.ignore_scope = None

    # ``highlighted`` has no job counter bucket today, so nothing on
    # ``LanguageEditJob`` needs to change. Keeping the write to the
    # single row minimises the surface area that could affect
    # unrelated findings (requirement #9).
    db.commit()

    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == finding.job_id).first()
    first_def_map = _build_first_definition_map(job, db) if job else {}
    ambiguous_scan_map = (
        _build_ambiguous_scan_map(job, db, [finding]) if job else {}
    )
    ab03_pair_map = _build_ab03_pair_map(job, db) if job else {}
    idx_translator = _build_para_index_translator_for_job(job, db) if job else {}

    return {
        "ok": True,
        "finding_id": finding.id,
        "status": finding.status,
        "job": {
            "job_id": job.job_id,
            "total_findings": job.total_findings,
            "accepted_count": job.accepted_count,
            "edited_count": job.edited_count,
            "rejected_count": job.rejected_count,
        } if job else None,
        "finding": _serialize_finding_row(
            finding, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
        ),
    }


@router.post("/language-edit/jobs/{job_id}/batch-decide")
def batch_decide_findings(
    job_id: str,
    body: BatchDecideRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Apply the same decision to a list of findings in one
    transaction.

    * Only processes findings that both belong to ``job_id`` and are
      still pending. Items that don't exist, belong to a different
      job, or are already decided are reported in ``failed`` with a
      short reason; the rest still commit. The reviewer sees a
      partial-success toast and the UI can leave the failed cards
      pending for retry.
    * If any processed finding is an AB rule AND the decision is
      ``accepted`` / ``edited``, the server-side abbreviations
      re-analysis runs exactly ONCE at the end (instead of per
      finding). Non-AB categories never trigger it.
    * Job counters are recomputed once from the final row set so
      they can't drift under partial failures.

    The response mirrors ``decide_finding`` on structure (``ok``,
    ``job``, optional ``findings`` + ``reanalyzed`` when the
    re-analysis ran) so the frontend can reuse its refresh logic.
    """
    _require_language_user(current_user)
    _job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == job_id).first()
    if _job:
        wf_access.ensure_can_write_file_id(db, current_user, _job.file_id)
        _ensure_not_locked_by_other(db, current_user, _job.file_id)
    if body.status not in ("accepted", "edited", "rejected", "highlighted"):
        raise HTTPException(
            status_code=400,
            detail="Invalid status. Must be accepted, edited, rejected, or highlighted.",
        )
    if not body.decisions:
        raise HTTPException(status_code=400, detail="decisions must be non-empty.")

    batch_scope: Optional[str] = None
    if body.status == "rejected":
        batch_scope = (body.ignore_scope or "once").strip().lower()
        if batch_scope not in ("once", "always"):
            raise HTTPException(
                status_code=400,
                detail="ignore_scope must be 'once' or 'always'.",
            )

    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")

    reviewer = (
        (get_user_full_name(current_user) if current_user else None)
        or body.reviewer
        or "editor"
    )
    decided_at = datetime.datetime.now(datetime.timezone.utc)

    # Map every requested finding id to its ORM row via a single IN
    # query so the batch is O(1) round trips regardless of size.
    ids = [d.finding_id for d in body.decisions]
    edited_lookup: dict[int, Optional[str]] = {
        d.finding_id: d.edited_text for d in body.decisions
    }
    rows_by_id = {
        r.id: r for r in (
            db.query(LanguageEditFinding)
            .filter(LanguageEditFinding.id.in_(ids))
            .all()
        )
    }

    processed: list[int] = []
    failed: list[dict] = []
    any_ab_resolved = False

    for d in body.decisions:
        fid = d.finding_id
        row = rows_by_id.get(fid)
        if row is None:
            failed.append({"finding_id": fid, "reason": "not_found"})
            continue
        if row.job_id != job_id:
            failed.append({"finding_id": fid, "reason": "wrong_job"})
            continue
        # Spec: bulk actions apply only to pending findings. An
        # already-decided row is skipped — it reports as ``failed`` so
        # the UI can surface it, but no silent re-decision happens.
        # Highlighted is "not yet resolved" and therefore eligible
        # (highlight alone doesn't count as resolved).
        if row.status in ("accepted", "edited", "rejected"):
            failed.append({"finding_id": fid, "reason": "already_resolved"})
            continue
        row.status = body.status
        row.edited_text = edited_lookup.get(fid) if body.status == "edited" else None
        row.reviewer = reviewer
        row.decided_at = decided_at
        row.ignore_scope = batch_scope if body.status == "rejected" else None
        processed.append(fid)
        if (
            body.status in ("accepted", "edited")
            and row.rule_id
            and row.rule_id.startswith("AB")
        ):
            any_ab_resolved = True

    # Commit the per-row status updates BEFORE running the AB
    # re-analysis so the helper sees the fresh decisions when it
    # reads existing findings.
    db.commit()

    # Re-analysis runs AT MOST once per batch, even when many AB
    # findings were accepted together. The helper is diff-based so
    # unchanged pending AB rows retain their ids.
    refreshed_rows: Optional[list[LanguageEditFinding]] = None
    if any_ab_resolved:
        try:
            refreshed_rows = _reanalyze_abbreviations_for_job(job, db)
        except Exception as exc:
            logger.exception("AB batch re-analysis failed: %s", exc)
            refreshed_rows = None

    # Recompute job counters authoritatively from the committed row
    # set — cheaper and more trustworthy than tracking deltas across
    # an unknown number of status transitions.
    from sqlalchemy import func as _sql_func
    status_counts = dict(
        db.query(LanguageEditFinding.status, _sql_func.count())
        .filter(LanguageEditFinding.job_id == job_id)
        .group_by(LanguageEditFinding.status)
        .all()
    )
    job.accepted_count = int(status_counts.get("accepted", 0))
    job.edited_count = int(status_counts.get("edited", 0))
    job.rejected_count = int(status_counts.get("rejected", 0))
    job.total_findings = int(sum(status_counts.values()))
    db.commit()

    response: dict = {
        "ok": True,
        "job_id": job_id,
        "processed": processed,
        "failed": failed,
        "job": {
            "job_id": job.job_id,
            "total_findings": job.total_findings,
            "accepted_count": job.accepted_count,
            "edited_count": job.edited_count,
            "rejected_count": job.rejected_count,
        },
    }
    if refreshed_rows is not None:
        # After AB Accept/Edit the definition map may have shifted;
        # rebuild once so the reference row attached to any AB04
        # finding in the refreshed bundle stays accurate.
        first_def_map = _build_first_definition_map(job, db) if job else {}
        ambiguous_scan_map = (
            _build_ambiguous_scan_map(job, db, refreshed_rows) if job else {}
        )
        ab03_pair_map = _build_ab03_pair_map(job, db) if job else {}
        idx_translator = _build_para_index_translator_for_job(job, db) if job else {}
        response["findings"] = [
            _serialize_finding_row(
                f, first_def_map, ambiguous_scan_map, ab03_pair_map, idx_translator,
            )
            for f in refreshed_rows
        ]
        response["reanalyzed"] = True
    return response


@router.post("/language-edit/jobs/{job_id}/export")
def export_redlined_docx(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Exports redlined DOCX with Word Tracked Changes and XML highlights, saving it in the same location as a new version."""
    _require_language_user(current_user)
    job = db.query(LanguageEditJob).filter(LanguageEditJob.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")

    file_record = db.query(models.File).filter(models.File.id == job.file_id).first()
    if not file_record or not os.path.exists(file_record.path):
        raise HTTPException(status_code=404, detail="Source DOCX file not found.")

    active_findings = (
        db.query(LanguageEditFinding)
        .filter(
            LanguageEditFinding.job_id == job_id,
            LanguageEditFinding.status.in_(["accepted", "edited", "highlighted"])
        )
        .order_by(LanguageEditFinding.para_index, LanguageEditFinding.start_offset.desc())
        .all()
    )

    doc, _ = docx_io.read_paragraphs(file_record.path)

    # Apply right-to-left within each paragraph so offsets remain valid
    for f in active_findings:
        para = docx_io.paragraph_at(doc, f.para_index)
        if para is not None:
            if f.status == "highlighted":
                color = "cyan" if f.category == "spelling" else "magenta" if f.category == "sentence" else "yellow"
                docx_io.apply_highlight_change(para, start=f.start_offset, end=f.end_offset, color=color)
            elif (
                isinstance(f.rule_id, str)
                and f.rule_id == "GS-003"
                and (f.edited_text or f.suggestion) == f.original_text
            ):
                # GS-003 italic-violation: text is unchanged, the fix
                # is a formatting change (apply w:i to the run). Using
                # the standard text-replacement path would write the
                # literal suggestion string into the document (and did
                # write *asterisks* when a decorative wrapper was used
                # as a visual cue). The formatting-only tracked-change
                # helper wraps the existing span in w:del + w:ins with
                # w:i on the inserted rPr — no character content
                # changes, but Word shows the italic as a tracked
                # revision the reviewer can Accept or Reject in Word.
                docx_io.apply_italic_tracked_change(
                    para,
                    start=f.start_offset,
                    end=f.end_offset,
                    author="S4c_LE",
                )
            else:
                target_text = f.edited_text if f.status == "edited" and f.edited_text else f.suggestion
                from app.core.review_stages import stage_author
                docx_io.apply_tracked_change(
                    para,
                    start=f.start_offset,
                    end=f.end_offset,
                    new_text=target_text,
                    author=stage_author("le") or "S4c_LE"
                )

    # 1. Archive previous file version in Archive/ folder before overwriting
    from app.domains.files import version_service
    base_path = os.path.dirname(file_record.path)
    try:
        version_service.archive_existing_file(
            db,
            existing_file=file_record,
            base_path=base_path,
            uploaded_by_id=None,
            reason="Language Edit review completed"
        )
    except Exception as err:
        logger.warning(f"Failed to archive previous file version: {err}")

    # 2. Save redlined DOCX to the exact same location as the new file version
    doc.save(file_record.path)

    # 3. Increment file record version and update timestamp
    file_record.version = (file_record.version or 1) + 1
    file_record.updated_at = datetime.datetime.now(datetime.timezone.utc)

    # Save export copy for download response
    out_dir = os.path.join(base_path, "jobs")
    os.makedirs(out_dir, exist_ok=True)
    filename_stem = os.path.splitext(file_record.filename)[0]
    out_path = os.path.join(out_dir, f"{filename_stem}_redline.docx")
    doc.save(out_path)

    job.status = "completed"
    db.commit()

    headers = {
        "X-File-Id": str(file_record.id),
        "X-File-Version": str(file_record.version),
        "Access-Control-Expose-Headers": "X-File-Id, X-File-Version"
    }

    return FileResponse(
        out_path,
        filename=f"{filename_stem}_redline.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers
    )



@router.get("/medical/umls-search")
def search_medical_term_umls(
    term: str,
    api_key: Optional[str] = None,
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """
    Search medical and pharmaceutical terms using NLM UMLS Terminology Services API.
    Returns matched concepts, canonical names, and CUIs.
    """
    _require_language_user(current_user)
    if not term or not term.strip():
        raise HTTPException(status_code=400, detail="Query term parameter is required.")

    from app.services.umls_service import validate_medical_term
    result = validate_medical_term(term, api_key=api_key)
    return {"ok": True, "data": result}


# ────────────────────────────────────────────────────────────────────
# Project-Specific Terms — per-project consistency configuration.
#
# Storage: ``Project.file_details['project_specific']`` (JSON). We
# deliberately do NOT add a new table — the configuration is small
# (at most a few dozen terms per project), the shape matches the
# existing JSON-blob convention used by ma_inputs / planning, and
# avoiding a migration keeps the rollout reversible.
# ────────────────────────────────────────────────────────────────────


_PROJECT_SPECIFIC_KEY = "project_specific"


def _get_project_specific_config(db: Session, project_id: Optional[int]) -> Optional[dict]:
    """Return the ``file_details['project_specific']`` dict for the
    project, or ``None`` when the project row or key is missing. Used
    by the analyze pre-pass and by the GET endpoint."""
    if not project_id:
        return None
    from app.domains.projects.models import Project
    row = db.query(Project).filter(Project.id == project_id).first()
    if not row:
        return None
    fd = row.file_details if isinstance(row.file_details, dict) else {}
    cfg = fd.get(_PROJECT_SPECIFIC_KEY)
    return cfg if isinstance(cfg, dict) else None


def _write_project_specific_config(
    db: Session, project_id: int, cfg: Optional[dict],
) -> None:
    """Persist ``cfg`` under ``file_details['project_specific']``.
    Passing ``None`` deletes the key. Follows the SQLAlchemy JSON
    idiom: assign a NEW dict so the ORM detects the mutation."""
    from app.domains.projects.models import Project
    row = db.query(Project).filter(Project.id == project_id).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found.")
    fd = dict(row.file_details or {}) if isinstance(row.file_details, dict) else {}
    if cfg is None:
        fd.pop(_PROJECT_SPECIFIC_KEY, None)
    else:
        fd[_PROJECT_SPECIFIC_KEY] = cfg
    row.file_details = fd
    db.commit()


class ProjectSpecificTermBody(BaseModel):
    """One row in the term list. ``id`` is a stable string so the UI
    can address each row across reorderings."""
    id: Optional[str] = None
    term: str
    selected: bool = True
    preferred: bool = False
    case_insensitive: bool = False


class ProjectSpecificConfigBody(BaseModel):
    """Full configuration shape for a PUT. ``enabled=False`` keeps
    the terms list around (so disabling + re-enabling doesn't drop
    the CE's selections) while making the detector short-circuit."""
    enabled: bool = True
    label: Optional[str] = None
    terms: list[ProjectSpecificTermBody] = []


@router.get("/projects/{project_id}/project-specific")
def get_project_specific_config(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Return the project's Project-Specific configuration. Clients
    use this to populate the Settings dialog and the sidebar chip.

    ``configured=False`` when no configuration exists yet — the UI
    then hides the chip."""
    _require_language_user(current_user)
    cfg = _get_project_specific_config(db, project_id)
    if cfg is None:
        return {
            "configured": False,
            "enabled": False,
            "label": None,
            "terms": [],
        }
    return {
        "configured": True,
        "enabled": bool(cfg.get("enabled")),
        "label": cfg.get("label"),
        "terms": cfg.get("terms") or [],
    }


@router.put("/projects/{project_id}/project-specific")
def put_project_specific_config(
    project_id: int,
    body: ProjectSpecificConfigBody,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Replace the project's Project-Specific configuration in one
    call. Gated to Admin / PM via the same helper the Rules Picker
    uses. The engine's analyze cache keys on ``rules_hash`` which
    incorporates the project configuration via
    ``_sha256_of_rules_input``, so saving a new selection
    automatically invalidates cached analysis for every file in the
    project on the next load."""
    user = _require_rules_editor(current_user)
    cfg = {
        "enabled": bool(body.enabled),
        "label": (body.label or "").strip() or None,
        "terms": [row.model_dump() for row in body.terms],
    }
    _write_project_specific_config(db, project_id, cfg)
    logger.info(
        "project_specific: updated config project=%s user=%s terms=%d enabled=%s",
        project_id, getattr(user, "username", None), len(cfg["terms"]), cfg["enabled"],
    )
    return {"ok": True, "config": cfg}


@router.post("/projects/{project_id}/project-specific/seed-jensen")
def seed_project_specific_jensen(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Install the canonical Jensen 10-term seed on this project.
    Overwrites any existing configuration. Gated to Admin / PM. The
    CE then opens Settings and deselects variants they don't want
    to validate."""
    user = _require_rules_editor(current_user)
    cfg = project_specific.jensen_default_config()
    _write_project_specific_config(db, project_id, cfg)
    logger.info(
        "project_specific: seeded Jensen defaults project=%s user=%s",
        project_id, getattr(user, "username", None),
    )
    return {"ok": True, "config": cfg}


@router.get("/projects/{project_id}/project-specific/findings")
def list_project_specific_findings_project_wide(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    """Cross-chapter aggregation — every ``project_specific`` finding
    across every file in the project, ordered by file then paragraph.
    Powers the sidebar's cross-chapter view so the CE can verify
    consistency without opening each chapter individually.

    Each row carries enough metadata (``file_id``, ``file_name``,
    ``chapter_id``) for the frontend to navigate to the exact
    chapter / paragraph."""
    _require_language_user(current_user)

    # Latest completed / in-review job per file in the project.
    latest_jobs_subq = (
        db.query(
            LanguageEditJob.file_id,
            func.max(LanguageEditJob.created_at).label("max_created_at"),
        )
        .filter(
            LanguageEditJob.project_id == project_id,
            LanguageEditJob.status.in_(("in_review", "completed")),
        )
        .group_by(LanguageEditJob.file_id)
        .subquery()
    )
    latest_jobs = (
        db.query(LanguageEditJob)
        .join(
            latest_jobs_subq,
            (LanguageEditJob.file_id == latest_jobs_subq.c.file_id)
            & (LanguageEditJob.created_at == latest_jobs_subq.c.max_created_at),
        )
        .all()
    )
    job_ids = [j.job_id for j in latest_jobs]
    if not job_ids:
        return {"total": 0, "findings": [], "files": []}

    rows = (
        db.query(LanguageEditFinding)
        .filter(
            LanguageEditFinding.job_id.in_(job_ids),
            LanguageEditFinding.category == "project_specific",
        )
        .order_by(
            LanguageEditFinding.file_id,
            LanguageEditFinding.para_index,
            LanguageEditFinding.start_offset,
        )
        .all()
    )

    file_ids = sorted({r.file_id for r in rows})
    file_meta: dict[int, dict] = {}
    if file_ids:
        files = db.query(models.File).filter(models.File.id.in_(file_ids)).all()
        for f in files:
            file_meta[f.id] = {
                "file_id": f.id,
                "file_name": f.name,
                "chapter_id": getattr(f, "chapter_id", None),
            }

    def _row_dict(f: LanguageEditFinding) -> dict:
        m = file_meta.get(f.file_id) or {}
        return {
            "id": f.id,
            "file_id": f.file_id,
            "file_name": m.get("file_name"),
            "chapter_id": m.get("chapter_id"),
            "para_index": f.para_index,
            "start_offset": f.start_offset,
            "end_offset": f.end_offset,
            "rule_id": f.rule_id,
            "original_text": f.original_text,
            "suggestion": f.suggestion,
            "message": f.message,
            "status": f.status,
            "advisory": (f.original_text or "") == (f.suggestion or ""),
        }

    return {
        "total": len(rows),
        "findings": [_row_dict(r) for r in rows],
        "files": list(file_meta.values()),
    }
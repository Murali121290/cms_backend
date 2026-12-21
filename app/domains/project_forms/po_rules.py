"""PO → draft instructions.

The PO parsers (app/domains/projects/po_intake) leave `extras` in Project.file_details. Each rule sends one
field (dotted path) of one template to a form stage. A rule on a child path (copyediting.reference_style)
wins over its parent (copyediting), which then leaves that child out. A field no rule covers goes to
"All stages" — nothing in the PO is lost — unless it is identity data (IGNORE).

The WK LWW services list is split per service (SERVICE_KEYWORDS).
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from app.domains.project_forms.stages import ALL, PM

IGNORE_STAGE = "Ignore"

# Not instructions: identity / bookkeeping data the project form already holds.
IGNORE = {
    "author_names", "author_name", "author_details", "author_contact", "author_codes", "publisher", "product_group",
    "ebook_isbn", "international_edition_isbn", "previous_edition_isbn", "copyright_year", "copyright_holder",
    "copyright_owner", "job_number", "document_type", "discipline", "submitted_by", "submitted_by_email",
    "form_fields", "track_workflows", "skip_planning", "project_mode", "po_filename", "po_template",
    "sample_chapter", "ma_first", "imprint", "product_code", "client_project_manager", "chapter_totals",
}

MA, ART, DES, PRE, LE, FP, R1, R2, IDX, DIG = ("Manuscript Analysis", "Art", "Design", "Preediting",
                                                "Language editing", "First Proof", "Revise1", "Revise2", "Index", "Digital")

DEFAULT_RULES: list[tuple[str, str, str]] = [
    # every template: Create Project form fields
    ("*", "fields.copyediting_level", LE), ("*", "fields.trim_size", DES), ("*", "fields.color", DES),
    ("*", "fields.chapter_count", MA), ("*", "fields.manuscript_pages", MA), ("*", "fields.estimated_pages", MA),
    ("*", "description", ALL), ("*", "additional_notes", ALL), ("*", "key_dates", PM), ("*", "batch_schedule", PM),
    ("*", "team", PM), ("*", "contacts", PM),
    # WK Book Launch Form
    ("wk_blf", "manuscript_info", MA), ("wk_blf", "manuscript_info.index_details", IDX),
    ("wk_blf", "art_info", ART), ("wk_blf", "design_info", DES), ("wk_blf", "digital_info", DIG),
    # production_specs repeats production_info + design_info on the BLF: left out
    ("wk_blf", "production_specs", IGNORE_STAGE),
    ("wk_blf", "production_info", ALL), ("wk_blf", "production_info.copyediting", LE),
    ("wk_blf", "production_info.copyediting.reference_style", PRE),
    ("wk_blf", "production_info.copyediting.double_number_figures_boxes_tables", PRE),
    ("wk_blf", "production_info.page_proofs", FP),
    ("wk_blf", "production_info.page_proofs.corrections_to_come_from", R1), ("wk_blf", "author_notes", ALL),
    # WK LWW PO (services_required is split per service)
    ("wk_lww", "printer_info", PM),
    # Jones & Bartlett launch memo
    ("jbl", "workflow", ALL), ("jbl", "partial_launch", ALL), ("jbl", "design", DES), ("jbl", "copyediting", LE),
    ("jbl", "copyediting.reference_style", PRE), ("jbl", "copyediting.manuscript_format", PRE),
    ("jbl", "copyediting.who_reviews_page_proofs", FP), ("jbl", "alt_text_needed", DIG), ("jbl", "index_by", IDX),
    ("jbl", "glossary", LE), ("jbl", "vendors", PM), ("jbl", "chapter_breakdown", MA),
    # Kendall Hunt RFQ
    ("kendall_hunt", "editorial_services", LE), ("kendall_hunt", "editorial_services.copyediting_style", PRE),
    ("kendall_hunt", "composition", FP), ("kendall_hunt", "composition.interior_design", DES),
    ("kendall_hunt", "art", ART), ("kendall_hunt", "ebook_format", DIG), ("kendall_hunt", "binding", DES),
    ("kendall_hunt", "project_type", ALL), ("kendall_hunt", "kh_contact", PM),
    # Human Kinetics RFQ
    ("human_kinetics", "schedule_rules", PM), ("human_kinetics", "vendor_updates", PM),
    ("human_kinetics", "production_editor", PM), ("human_kinetics", "preliminary_specs", MA),
    ("human_kinetics", "front_matter", MA), ("human_kinetics", "back_matter", MA), ("human_kinetics", "copyedit", LE),
    ("human_kinetics", "copyedit.reference_style", PRE), ("human_kinetics", "copyedit.endnote", PRE),
    ("human_kinetics", "copyedit.cross_ref_format", PRE), ("human_kinetics", "copyedit.items_to_cross_check", PRE),
    ("human_kinetics", "composition", FP), ("human_kinetics", "composition.index", IDX),
    ("human_kinetics", "illustrations", ART), ("human_kinetics", "author_photos", ART),
    ("human_kinetics", "search_photos", ART), ("human_kinetics", "epub", DIG), ("human_kinetics", "cover_design", DES),
    # Artech House transmittal
    ("artech_house", "chapter_breakdown", MA),
]

SERVICE_KEYWORDS = [
    (r"project manag", PM), (r"copyedit", LE), (r"art", ART), (r"proofread", FP), (r"composition|page makeup", FP),
    (r"index", IDX), (r"alt.?text|epub|digital|ebook", DIG), (r"design|cover", DES),
]


def _humanize(key: str) -> str:
    return re.sub(r"_+", " ", str(key)).strip().capitalize()


def _empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip() or v.strip().casefold() in {"n/a", "na", "none", "null", "-"}
    if isinstance(v, (list, dict)):
        return all(_empty(x) for x in (v.values() if isinstance(v, dict) else v))
    return False


def to_text(v: Any, skip: Iterable[str] = ()) -> str:
    """Readable text for a PO value: dicts become "Key: value; …", lists are joined."""
    skip = set(skip)
    if _empty(v):
        return ""
    if isinstance(v, dict):
        parts = []
        for k, x in v.items():
            if k in skip or _empty(x):
                continue
            t = to_text(x)
            if t:
                parts.append(f"{_humanize(k)}: {t}" if not isinstance(x, dict) else f"{_humanize(k)} — {t}")
        return "; ".join(parts)
    if isinstance(v, list):
        return "; ".join(t for t in (to_text(x) for x in v) if t)
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return str(v).strip()


def _get(data: dict, path: str) -> Any:
    cur: Any = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def rules_for(rule_rows: Iterable, template: Optional[str]) -> dict[str, str]:
    """field → stage for this template ("*" rules first, the template's own rules override)."""
    out: dict[str, str] = {}
    rows = list(rule_rows)
    for r in rows:
        if r.template == "*":
            out[r.field] = r.form_stage
    for r in rows:
        if template and r.template == template:
            out[r.field] = r.form_stage
    return out


def draft_rows(extras: dict, fields: dict, template: Optional[str], rule_rows: Iterable) -> list[dict]:
    """[{form_stage, text, po_field}] for a parsed PO. `extras` = file_details, `fields` = project columns."""
    rules = rules_for(rule_rows, template)
    data = {**(extras or {}), "fields": fields or {}}
    out: list[dict] = []

    def add(stage: str, text: str, field: str):
        if stage and stage != IGNORE_STAGE and text:
            out.append({"form_stage": stage, "text": text[:8000], "po_field": field})

    covered_top = set()
    for field, stage in sorted(rules.items(), key=lambda kv: kv[0].count(".")):
        val = _get(data, field)
        if _empty(val):
            continue
        covered_top.add(field.split(".")[0])
        prefix = field + "."
        children = {f.split(".")[field.count(".") + 1] for f in rules if f.startswith(prefix)}
        if isinstance(val, dict):
            text = to_text(val, skip=children)
        else:   # a single value or a list: say what it is ("Reference style: APA, 7e")
            text = to_text(val)
            text = f"{_humanize(field.rsplit('.', 1)[-1])}: {text}" if text else ""
        add(stage, text, field)

    # WK LWW services list: one instruction per service
    services = data.get("services_required")
    if isinstance(services, list):
        covered_top.add("services_required")
        for s in services:
            name = str((s or {}).get("service") or "").strip() if isinstance(s, dict) else str(s)
            note = str((s or {}).get("note") or "").strip() if isinstance(s, dict) else ""
            if not name or note.upper() == "N/A":
                continue
            stage = next((st for pat, st in SERVICE_KEYWORDS if re.search(pat, name, re.I)), ALL)
            add(stage, f"{name}: {note}" if note else name, f"services_required[{name}]")

    # Anything else the parser found and no rule covers → All stages
    for key, val in (extras or {}).items():
        if key in covered_top or key in IGNORE or key == "fields" or _empty(val):
            continue
        text = to_text(val)
        if text:
            add(ALL, f"{_humanize(key)}: {text}", key)
    return out

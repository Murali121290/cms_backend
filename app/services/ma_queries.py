"""Queries raised on the Manuscript Analysis page (Step ③ Queries).

They are ordinary Query Form rows (project_queries) raised From the project's group that holds Manuscript
Analysis ("Manuscript › Input" on BEP), so they show in the PM inbox (To PM → With PM) and in the later team's
popup (To a team → Open) exactly like queries raised anywhere else.

What is MA-specific:
  * Complete & notify PM needs "No queries" ticked or at least one query not mailed yet, so the PM knows MA checked.
  * The MA-complete mail lists the queries not mailed yet: customer queries, then notes to later teams.
  * After MA is complete, new MA queries go to the PM with a short mail ("Send new queries to PM").
The ids already mailed are kept in project.file_details["ma_first"]["queries_mailed"] (no table change).
"""
from __future__ import annotations

import html
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.project_forms import groups as G
from app.domains.project_forms import stages as fs
from app.domains.project_forms.models import ProjectQuery

MA_STAGE = "Manuscript Analysis"


def ma_key(pg: "G.ProjectGroups") -> str:
    """The form row MA raises queries from: the group holding Manuscript Analysis, else the first manuscript group."""
    if pg.legacy:
        return MA_STAGE
    keys, flagged = G.translate_legacy(MA_STAGE, pg)
    if not flagged and keys:
        return keys[0]
    first = next((g.key for g in pg.groups if g.track == "manuscript"), None)
    return first or MA_STAGE


def _code(project) -> str:
    return getattr(project, "project_code", None) or getattr(project, "code", "") or ""


def _meta(project) -> dict:
    fd = project.file_details if isinstance(getattr(project, "file_details", None), dict) else {}
    ma = fd.get("ma_first")
    return ma if isinstance(ma, dict) else {}


def mailed_ids(project) -> set[int]:
    return {int(i) for i in (_meta(project).get("queries_mailed") or []) if str(i).isdigit()}


def mark_mailed(project, ids) -> None:
    ids = {int(i) for i in ids}
    if not ids:
        return
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    ma = dict(fd.get("ma_first") or {})
    ma["queries_mailed"] = sorted(mailed_ids(project) | ids)
    fd["ma_first"] = ma
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:  # noqa: BLE001
        pass


def ma_queries(db: Session, project, pg: Optional["G.ProjectGroups"] = None) -> list[ProjectQuery]:
    """Queries raised from MA's form row on this project (oldest first)."""
    code = _code(project)
    pg = pg or G.project_groups(db, code)
    key = ma_key(pg)
    rows = db.query(ProjectQuery).filter(ProjectQuery.project_code == code).order_by(ProjectQuery.id).all()
    return [q for q in rows if G.matches(q.from_stage, key, pg) or q.from_stage == MA_STAGE]


def unmailed(db: Session, project, pg: Optional["G.ProjectGroups"] = None) -> list[ProjectQuery]:
    done = mailed_ids(project)
    return [q for q in ma_queries(db, project, pg) if q.id not in done]


def ensure_checked(db: Session, project, no_queries: bool) -> None:
    """Complete & notify PM: "No queries" ticked, or at least one MA query not mailed yet (409 otherwise)."""
    if no_queries or unmailed(db, project):
        return
    from fastapi import HTTPException, status
    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                        detail="Step ③ Queries: add at least one query, or tick “No queries for this batch”, "
                               "so the PM knows you checked.")


# ── mail tables ──────────────────────────────────────────────────────────────────────────────────

_TH = "padding:6px 8px;border:1px solid #e5e7eb;background:#f3f4f6;text-align:left;font-size:12.5px;color:#374151;"
_TD = "padding:6px 8px;border:1px solid #e5e7eb;font-size:12.5px;color:#111827;vertical-align:top;"
_H3 = ("font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:#374151;margin:18px 0 6px;"
       "border-bottom:1px solid #e5e7eb;padding-bottom:4px;")


def _table(qs: list[ProjectQuery], pg, with_to: bool) -> tuple[str, str]:
    head = ["Chapter", "Q#", "Category", "Location", "Query"] + (["To"] if with_to else [])
    rows_html, rows_text = [], []
    for q in qs:
        cells = [fs.chapter_label(q.project_code, q.chapter), f"Q{q.query_no}", q.category or "—", q.location or "—",
                 q.text or ""] + ([pg.label(q.to_stage) or q.to_stage] if with_to else [])
        rows_html.append("<tr>" + "".join(f'<td style="{_TD}">{html.escape(str(c))}</td>' for c in cells) + "</tr>")
        to = f" → {cells[-1]}" if with_to else ""
        rows_text.append(f"- {cells[0]} {cells[1]} [{cells[2]}] {cells[3]}: {q.text}{to}")
    tbl = ('<table style="width:100%;border-collapse:collapse;margin:6px 0 10px;">'
           + "<tr>" + "".join(f'<th style="{_TH}">{h}</th>' for h in head) + "</tr>" + "".join(rows_html) + "</table>")
    return tbl, "\n".join(rows_text)


def mail_block(qs: list[ProjectQuery], pg, *, any_query_ever: bool = True) -> tuple[str, str]:
    """(html, text): customer queries (To PM) and notes passed to later teams (no action for the PM)."""
    to_pm = [q for q in qs if q.to_stage == fs.PM]
    to_team = [q for q in qs if q.to_stage != fs.PM]
    h, t = [], []
    if to_pm:
        tbl, txt = _table(to_pm, pg, with_to=False)
        n = len(to_pm)
        h.append(f'<div style="{_H3}">Queries for the customer ({n})</div>'
                 '<p style="margin:0 0 4px;font-size:13px;">In your Query Form inbox (With PM), ready to send to the customer.</p>'
                 + tbl)
        t.append(f"Queries for the customer ({n}) - in your Query Form inbox, ready to send:\n{txt}")
    if to_team:
        tbl, txt = _table(to_team, pg, with_to=True)
        n = len(to_team)
        h.append(f'<div style="{_H3}">Notes passed to later teams ({n})</div>'
                 '<p style="margin:0 0 4px;font-size:13px;">No action for you: each team sees its note when it starts the chapter.</p>'
                 + tbl)
        t.append(f"Notes passed to later teams ({n}) - no action for you:\n{txt}")
    if not qs and not any_query_ever:
        h.append(f'<div style="{_H3}">Queries</div><p style="margin:0;font-size:13px;"><b>MA found no queries.</b></p>')
        t.append("Queries: MA found no queries.")
    return "".join(h), "\n\n".join(t)


def send_new_queries_mail(db: Session, project, actor: Optional[str]) -> dict:
    """After MA is complete: mail the PM the MA queries not mailed yet and mark them mailed."""
    from fastapi import HTTPException, status
    from app.domains.notifications.email_service import send_email
    from app.domains.workflow.api_v1 import _project_pm_contacts, _wrap_event_html, _first_name_of

    code = _code(project)
    pg = G.project_groups(db, code)
    qs = unmailed(db, project, pg)
    if not qs:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No new queries to send.")
    pm_email, pm_name, hybrid = _project_pm_contacts(db, project)
    to = [e for e in (pm_email, hybrid) if e]
    n_pm = sum(1 for q in qs if q.to_stage == fs.PM)
    subj = f"{code} : {len(qs)} new quer{'y' if len(qs) == 1 else 'ies'} from Manuscript Analysis"
    if n_pm:
        subj += f" ({n_pm} for the customer)"
    block_html, block_text = mail_block(qs, pg)
    who = _first_name_of(db, actor) if actor else None
    intro = (f"Hi {html.escape(pm_name or 'Project Manager')},<br><br>{html.escape(who or 'The MA team')} added "
             f"queries after Manuscript Analysis was completed. Open Instructions &amp; queries → Query Form.")
    body_html = f'<p style="font-size:13px;">{intro}</p>{block_html}'
    body_text = (f"Hi {pm_name or 'Project Manager'},\n\n{who or 'The MA team'} added queries after Manuscript "
                 f"Analysis was completed.\n\n{block_text}\n\nOpen Instructions & queries > Query Form.")
    if to:
        send_email(to_email=", ".join(to), subject=subj, text_body=body_text,
                   html_body=_wrap_event_html(subj, code, getattr(project, "client_name", None) or "", body_html,
                                              color="#6d4bc4"))
    mark_mailed(project, [q.id for q in qs])
    db.commit()
    return {"sent": len(qs), "to": to}


def payload(db: Session, project) -> dict:
    """What Step ③ needs: MA's form row, the chapters with the To rows allowed from it, categories, MA's queries."""
    from app.domains.project_forms import service as svc
    code = _code(project)
    pg = G.project_groups(db, code)
    key = ma_key(pg)
    chapters = []
    for c in svc.form_chapters(db, code, pg):
        if c["track"] == "intake" or (c["chapter"] or "").lower() == "inputs":
            continue
        allowed = c["allowed_to"].get(key)
        if allowed is None:      # legacy / no matrix row for MA: any later row plus the PM
            allowed = [k for k in pg.keys if k != key]
        chapters.append({"chapter": c["chapter"], "label": c["label"], "track": c["track"],
                         "to": [{"key": k, "label": pg.label(k)} for k in allowed]})
    done = mailed_ids(project)
    return {
        "project_code": code,
        "from_stage": key,
        "from_label": pg.label(key),
        "categories": list(svc.CATEGORIES),
        "chapters": chapters,
        "queries": [{**svc.serialize_query(q, pg), "mailed": q.id in done} for q in ma_queries(db, project, pg)],
    }

"""Hold / resume emails to the stage owners: "Chapter On Hold", "Chapter Resumed", "Project On Hold",
"Project Resumed" (Settings → Stage Transition Notifications).

Never sent automatically: the hold / close-hold endpoints return a draft; the PM approves it in the email popup and
the send endpoint rebuilds the same email from the hold rows (only subject / To / CC can be changed there).

Recipients — To: owners + group emails of the stages of the chapter's own workflow (chapter emails; a mix of
tracks gets the union) or of all three workflows (project emails). CC: PM + hybrid PM.
"""
from __future__ import annotations

import html
import logging
from collections import defaultdict
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterHold, ChapterInfo, StageDetail

logger = logging.getLogger(__name__)

CHAPTER_HOLD, CHAPTER_RESUMED, PROJECT_HOLD, PROJECT_RESUMED = (
    "chapter_hold", "chapter_resumed", "project_hold", "project_resumed")
HOLD_EMAIL_KINDS = (CHAPTER_HOLD, CHAPTER_RESUMED, PROJECT_HOLD, PROJECT_RESUMED)
_COLOR = {CHAPTER_HOLD: "#475569", PROJECT_HOLD: "#475569", CHAPTER_RESUMED: "#0f766e", PROJECT_RESUMED: "#0f766e"}
_TRACKS = ("manuscript", "art", "design", "cover")


def _template_key(kind: str) -> str:
    from app.domains.workflow import transition_settings_api as ts
    return {CHAPTER_HOLD: ts.CHAPTER_ON_HOLD_KEY, CHAPTER_RESUMED: ts.CHAPTER_RESUMED_KEY,
            PROJECT_HOLD: ts.PROJECT_ON_HOLD_KEY, PROJECT_RESUMED: ts.PROJECT_RESUMED_KEY}[kind]


def _template(db: Session, client_div: str, wf: Optional[str], key: str) -> Optional[dict]:
    """Stored entry of the event, else its default (enabled). None when it is switched off."""
    from app.domains.workflow.transition_settings_api import PLAN_EVENT_DEFAULT_ENTRIES, _get_raw_config_for_client
    try:
        cfg, _, _ = _get_raw_config_for_client(db, client_div or "default", workflow_name=wf)
    except Exception as e:  # noqa: BLE001
        logger.warning("Transition config for %s not readable: %s", client_div, e)
        cfg = {}
    entry = cfg.get(key) if isinstance(cfg, dict) else None
    entry = entry if isinstance(entry, dict) else dict(PLAN_EVENT_DEFAULT_ENTRIES[key])
    if entry.get("enabled", True) is False:
        logger.info("'%s' notification is disabled for %s.", key, client_div)
        return None
    return entry


def _d(value) -> str:
    d = stage_service.local_date(value) if value is not None and not isinstance(value, date) else value
    return d.strftime("%d %b %Y") if d else "—"


def _user_name(db: Session, ident: Optional[str]) -> str:
    from app.models import User
    if not ident:
        return "—"
    u = db.query(User).filter(User.username == ident).first()
    if u:
        full = " ".join(p for p in ((u.first_name or "").strip(), (u.last_name or "").strip()) if p)
        return full or u.username
    return ident


def _is_done(sd: StageDetail) -> bool:
    return (sd.stage_status or "").lower() in ("completed", "complete") or bool(sd.actual_end_date)


def _old_dates(sd: StageDetail) -> tuple[Optional[str], Optional[str]]:
    """Planned (start, due) before the latest re-plan of this row, from its history (None when not changed)."""
    for h in reversed(sd.history or []):
        if not isinstance(h, dict):
            continue
        if isinstance(h.get("before"), dict) and isinstance(h.get("after"), dict) and "planned_end_date" in h["after"]:
            return ((h["before"].get("planned_start_date") or "").split("T")[0] or None,
                    (h["before"].get("planned_end_date") or "").split("T")[0] or None)
        if h.get("action") == "replanned" and isinstance(h.get("planned_end"), dict):
            return ((h.get("planned_start") or {}).get("from"), h["planned_end"].get("from"))
    return None, None


def build(db: Session, project, kind: str, holds: list[ChapterHold], *, actor: Optional[str] = None) -> Optional[dict]:
    """The rendered email (draft dict) or None when the event is off / nobody to send to. Never raises."""
    try:
        return _build(db, project, kind, holds, actor=actor)
    except Exception as e:  # noqa: BLE001
        logger.error("Hold email %s for %s failed: %s", kind, getattr(project, "project_code", "?"), e, exc_info=True)
        return None


def _build(db: Session, project, kind: str, holds: list[ChapterHold], *, actor: Optional[str]) -> Optional[dict]:
    from app.domains.clients.models import Client
    from app.domains.workflow import api_v1 as v1

    if kind not in HOLD_EMAIL_KINDS or not holds:
        return None
    code = project.project_code
    main_wf = (project.workflow_name or "").strip() or None
    client_div = project.division_code or "default"
    key = _template_key(kind)
    tpl = _template(db, client_div, main_wf, key)
    if tpl is None:
        return None

    is_project = kind in (PROJECT_HOLD, PROJECT_RESUMED)
    labels = sorted({h.chapters for h in holds if h.chapters}, key=stage_service.chapter_sort_key)
    infos = {i.chapters: i for i in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()}

    # ── recipients ──
    if is_project:
        owner_emails = v1._all_track_owner_emails(db, project, main_wf, code)
    else:
        owner_emails, seen, done_wfs = [], set(), set()
        for lab in labels:
            wf = v1.plan_track_workflow(db, project, stage_service.chapter_track(lab), main_wf) \
                or ((infos.get(lab).workflow if infos.get(lab) else None) or main_wf)
            if not wf or wf in done_wfs:
                continue
            done_wfs.add(wf)
            for em in v1._workflow_stage_owner_emails(db, v1._ordered_workflow_rows(db, wf), code):
                if em.lower() not in seen:
                    seen.add(em.lower())
                    owner_emails.append(em)
    pm_email, pm_name, hybrid_pm_email = v1._project_pm_contacts(db, project)
    to, cc = v1._resolve_event_recipients(tpl.get("to") or ["{workflow_stage_owners}"],
                                          tpl.get("cc") or ["{project_manager_email}"],
                                          owner_emails, pm_email, hybrid_pm_email)
    if not to:
        logger.warning("Hold email %s for %s: no recipients.", kind, code)
        return None

    owner_cache: dict = {}

    def owner(stage: Optional[str]) -> str:
        if not stage:
            return "—"
        if stage not in owner_cache:
            users = stage_service.stage_owner_users(db, stage, code)
            names = [" ".join(p for p in ((u.first_name or "").strip(), (u.last_name or "").strip()) if p) or u.username
                     for u in users]
            if not names:
                _, group = stage_service.stage_recipients(db, stage, code)
                names = [group] if group else []
            owner_cache[stage] = ", ".join(names) or "—"
        return owner_cache[stage]

    sds = db.query(StageDetail).filter(StageDetail.project == code).order_by(StageDetail.id).all()
    rows_of = defaultdict(list)
    for s in sds:
        rows_of[s.chapters].append(s)

    first = holds[0]
    resolved = [h for h in holds if h.resolved_at]
    resume_day = stage_service.local_date(resolved[0].resume_date) if resolved and resolved[0].resume_date else None
    note = next((h.resolution_note for h in holds if h.resolution_note), None)
    blocks: dict = {}

    # ── tables ──
    if kind == CHAPTER_HOLD:
        h_rows, t_rows = [], []
        for lab in labels:
            info = infos.get(lab)
            stage = (info.stage_name if info else None) or next((h.stage_name for h in holds if h.chapters == lab), None)
            sd = next((s for s in rows_of.get(lab, []) if s.stage_name == stage), None)
            due = _d(sd.planned_end_date) if sd else "—"
            title = (info.chapter_title if info else None) or ""
            h_rows.append([f"<b>{html.escape(lab)}</b>", html.escape(title), html.escape(stage or "—"),
                           html.escape(owner(stage)), html.escape(due)])
            t_rows.append([lab, title, stage or "—", owner(stage), due])
        hdr = ["Chapter", "Title", "Current stage", "Stage owner", "Stage due"]
        blocks["{hold_chapter_table}"] = (v1._html_table(hdr, h_rows), v1._text_table(hdr, t_rows))

    if kind == PROJECT_HOLD:
        by_track: dict = defaultdict(lambda: defaultdict(int))
        for lab, info in infos.items():
            tr = stage_service.chapter_track(lab)
            if tr not in _TRACKS or (info.status or "").lower() == "complete":
                continue
            by_track[tr][info.stage_name or "Not started"] += 1
        h_rows, t_rows = [], []
        for tr in _TRACKS:
            if tr not in by_track:
                continue
            n = sum(by_track[tr].values())
            stages = ", ".join(f"{st} ({c})" for st, c in by_track[tr].items())
            h_rows.append([v1._TRACK_LABEL[tr], str(n), html.escape(stages)])
            t_rows.append([v1._TRACK_LABEL[tr], str(n), stages])
        hdr = ["Track", "Chapters in progress", "Stages now"]
        blocks["{hold_track_summary}"] = (v1._html_table(hdr, h_rows), v1._text_table(hdr, t_rows))

    if kind in (CHAPTER_RESUMED, PROJECT_RESUMED):
        own_held = {h.chapters for h in db.query(ChapterHold).filter(
            ChapterHold.project == code, ChapterHold.scope == "chapter", ChapterHold.resolved_at.is_(None))}
        chapters = labels if kind == CHAPTER_RESUMED else sorted(
            (c for c in rows_of if stage_service.chapter_track(c) in _TRACKS and c not in own_held),
            key=stage_service.chapter_sort_key)

        def span(old, new):
            n = _d(new)
            if old and old != (stage_service.local_date(new).isoformat() if new else None):
                o = _d(date.fromisoformat(old))
                return (f'<span style="color:#9ca3af;text-decoration:line-through">{html.escape(o)}</span> '
                        f'<b style="color:#0f766e">{html.escape(n)}</b>', f"{o} -> {n}")
            return html.escape(n), n

        h_rows, t_rows = [], []
        summary: dict = {}
        for lab in chapters:
            for s in rows_of.get(lab, []):
                if _is_done(s):
                    continue
                o_start, o_due = _old_dates(s)
                sh, st_ = span(o_start, s.planned_start_date)
                dh, dt_ = span(o_due, s.planned_end_date)
                if kind == CHAPTER_RESUMED or len(chapters) <= 3:
                    pre_h = [f"<b>{html.escape(lab)}</b>"] if kind == PROJECT_RESUMED else []
                    pre_t = [lab] if kind == PROJECT_RESUMED else []
                    h_rows.append(pre_h + [html.escape(s.stage_name), html.escape(owner(s.stage_name)), sh, dh])
                    t_rows.append(pre_t + [s.stage_name, owner(s.stage_name), st_, dt_])
                tr = stage_service.chapter_track(lab)
                agg = summary.setdefault(tr, {"chapters": set(), "before": None, "after": None})
                agg["chapters"].add(lab)
                new_due = stage_service.local_date(s.planned_end_date) if s.planned_end_date else None
                old_due = date.fromisoformat(o_due) if o_due else new_due
                agg["after"] = max(filter(None, [agg["after"], new_due]), default=None)
                agg["before"] = max(filter(None, [agg["before"], old_due]), default=None)
        if kind == PROJECT_RESUMED and len(chapters) > 3:
            # big projects: one row per track and stage (first start, last due) instead of every chapter
            per: dict = {}
            for lab in chapters:
                for s in rows_of.get(lab, []):
                    if _is_done(s):
                        continue
                    k = (stage_service.chapter_track(lab), s.stage_name)
                    p = per.setdefault(k, {"start": None, "due": None, "n": set()})
                    sd_, dd_ = stage_service.local_date(s.planned_start_date), stage_service.local_date(s.planned_end_date)
                    p["start"] = min(filter(None, [p["start"], sd_]), default=None)
                    p["due"] = max(filter(None, [p["due"], dd_]), default=None)
                    p["n"].add(lab)
            for (tr, st), p in per.items():
                h_rows.append([v1._TRACK_LABEL.get(tr, tr), f"<b>{html.escape(st)}</b>", html.escape(owner(st)),
                               str(len(p["n"])), html.escape(_d(p["start"])), html.escape(_d(p["due"]))])
                t_rows.append([v1._TRACK_LABEL.get(tr, tr), st, owner(st), str(len(p["n"])), _d(p["start"]), _d(p["due"])])
            hdr = ["Track", "Stage", "Owner", "Chapters", "First start", "Last due"]
        else:
            hdr = (["Chapter"] if kind == PROJECT_RESUMED else []) + ["Stage", "Owner", "Start", "Due"]
        blocks["{resume_schedule_table}"] = (
            v1._html_table(hdr, h_rows) if h_rows else '<p style="color:#6b7280">No stages left to do.</p>',
            v1._text_table(hdr, t_rows) if t_rows else "No stages left to do.")
        s_h, s_t = [], []
        for tr in _TRACKS:
            if tr in summary:
                a = summary[tr]
                s_h.append([v1._TRACK_LABEL[tr], str(len(a["chapters"])),
                            f'<span style="color:#9ca3af">{html.escape(_d(a["before"]))}</span>',
                            f'<b style="color:#0f766e">{html.escape(_d(a["after"]))}</b>'])
                s_t.append([v1._TRACK_LABEL[tr], str(len(a["chapters"])), _d(a["before"]), _d(a["after"])])
        hdr2 = ["Track", "Chapters", "Last due before", "Last due now"]
        blocks["{resume_track_summary}"] = (v1._html_table(hdr2, s_h), v1._text_table(hdr2, s_t))
        still = sorted(own_held, key=stage_service.chapter_sort_key) if kind == PROJECT_RESUMED else []
        blocks["{still_on_hold}"] = ((f"<p>Still on hold (their own hold): <b>{html.escape(', '.join(still))}</b></p>",
                                      f"Still on hold (their own hold): {', '.join(still)}") if still else ("", ""))
        blocks["{resume_note_line}"] = ((f"<p>Note from PM: {html.escape(note)}</p>", f"Note from PM: {note}")
                                        if note else ("", ""))

    # ── inline values ──
    client_obj = db.query(Client).filter(Client.id == project.client_id).first() if project.client_id else None
    client_name = project.client_name or (client_obj.company if client_obj else client_div)
    inline = {
        "{client_name}": client_name or "",
        "{customer_name}": client_name or "",
        "{client_short}": v1._client_short(client_obj.company if client_obj else client_name, client_div),
        "{project_code}": code,
        "{project_title}": project.project_title or "",
        "{project_title_line}": v1._title_line(code, project.project_title, project.edition),
        "{chapter_list}": ", ".join(labels) if labels else "",
        "{hold_reason}": first.reason or "—",
        "{held_since}": _d(first.held_at),
        "{held_by}": _user_name(db, first.held_by),
        "{resume_date}": _d(resume_day) if resume_day else "—",
        "{resume_note}": note or "",
        "{resumed_by}": _user_name(db, actor or (resolved[0].resolved_by if resolved else None)),
        "{project_manager_email}": ", ".join(e for e in [pm_email, hybrid_pm_email] if e),
        "{project_manager_name}": pm_name or project.project_manager or "Project Manager",
        "{workflow_stage_owners}": ", ".join(to),
    }
    from app.domains.workflow.transition_settings_api import PLAN_EVENT_DEFAULT_ENTRIES
    defaults = PLAN_EVENT_DEFAULT_ENTRIES[key]
    subject = (tpl.get("subject") or "").strip() or defaults["subject"]
    for k, v in inline.items():
        subject = subject.replace(k, str(v))
    for k in blocks:
        subject = subject.replace(k, "")
    body_text, body_html = v1._render_event_body(tpl.get("body") or defaults["body"], inline, blocks)
    html_body = v1._wrap_event_html(subject, code, client_name or "", body_html, color=_COLOR[kind], template_name=key)
    return {
        "kind": kind, "project_id": project.id, "project_code": code, "chapters": labels, "reason": first.reason,
        "hold_ids": [h.id for h in holds], "template_key": key,
        "subject": subject, "to": list(to), "cc": list(cc), "html": html_body, "body_text": body_text,
    }


def drafts(db: Session, project, kind: str, holds: list[ChapterHold], *, actor: Optional[str] = None) -> list[dict]:
    """[draft] for an endpoint response (body_text dropped), or [] when nothing would be sent."""
    d = build(db, project, kind, holds, actor=actor)
    if not d:
        return []
    return [{k: v for k, v in d.items() if k != "body_text"}]


def send(db: Session, project, kind: str, hold_ids: list[int], *, subject: Optional[str] = None,
         to: Optional[list[str]] = None, cc: Optional[list[str]] = None, actor: Optional[str] = None) -> dict:
    """Rebuild the approved email from its hold rows and send it (subject / To / CC may be overridden)."""
    from fastapi import HTTPException, status
    from app.domains.notifications.email_service import send_email

    if kind not in HOLD_EMAIL_KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"kind must be one of {', '.join(HOLD_EMAIL_KINDS)}")
    holds = db.query(ChapterHold).filter(ChapterHold.id.in_(hold_ids or [0]),
                                         ChapterHold.project == project.project_code).order_by(ChapterHold.id).all()
    if not holds:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hold not found for this project.")
    want_scope = "project" if kind in (PROJECT_HOLD, PROJECT_RESUMED) else "chapter"
    if any(h.scope != want_scope for h in holds):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="These holds don't match the email kind.")
    d = build(db, project, kind, holds, actor=actor)
    if not d:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="No email to send (disabled in Transition Notifications, or no recipients).")

    def _clean(lst):
        out, seen = [], set()
        for em in lst or []:
            em = (em or "").strip()
            if em and "@" in em and em.lower() not in seen:
                seen.add(em.lower())
                out.append(em)
        return out

    final_subject = (subject or "").strip() or d["subject"]
    final_to = _clean(to) if to is not None else d["to"]
    final_cc = _clean(cc) if cc is not None else d["cc"]
    if not final_to:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one To address is required.")
    final_cc = [c for c in final_cc if c.lower() not in {t.lower() for t in final_to}]
    logger.info("[hold-email] %s %s by %s to %s cc %s", project.project_code, kind, actor, final_to, final_cc)
    send_email(to_email=", ".join(final_to), subject=final_subject, text_body=d["body_text"], html_body=d["html"],
               cc_emails=final_cc or None)
    return {"sent": True, "subject": final_subject, "to": final_to, "cc": final_cc}

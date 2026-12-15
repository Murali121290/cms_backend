import zoneinfo
from datetime import datetime, timezone
from typing import Any, Optional
from sqlalchemy.orm import Session
from ..models import WebPdfProject, WebPdfHistory

_KOLKATA_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")


def _iso_utc(dt_val: Optional[datetime]) -> Optional[str]:
    if not dt_val:
        return None
    # Timestamps in the PostgreSQL DB are recorded in local Asia/Kolkata time without tzinfo.
    # We attach the local timezone and convert to UTC before sending to frontend.
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=_KOLKATA_TZ)
    return dt_val.astimezone(timezone.utc).isoformat()


def _get_project_timeline_meta(db: Session, project_ids: list[int]) -> dict[int, dict[str, Optional[str]]]:
    if not project_ids:
        return {}
    from sqlalchemy import text
    query = text("""
        SELECT 
            p.id,
            COALESCE(
                (SELECT max(h.created_at) FROM post_prod_web_pdf_history h WHERE h.project_id = p.id AND h.result_type = 'assignee_change' AND h.new_assignee IS NOT NULL),
                CASE WHEN p.assignee IS NOT NULL THEN p.uploaded_at ELSE NULL END
            ) as assigned_at,
            (SELECT min(h.created_at) FROM post_prod_web_pdf_history h WHERE h.project_id = p.id AND h.result_type != 'assignee_change') as started_at,
            CASE 
                WHEN p.status IN ('Glossary Linked', 'Completed') 
                     OR EXISTS (SELECT 1 FROM post_prod_web_pdf_history h WHERE h.project_id = p.id AND h.result_type IN ('glossary_links', 'final_validation'))
                THEN (SELECT max(h.created_at) FROM post_prod_web_pdf_history h WHERE h.project_id = p.id AND h.result_type IN ('glossary_links', 'final_validation'))
                ELSE NULL
            END as completed_at
        FROM post_prod_web_pdf_projects p
        WHERE p.id IN :ids
    """)
    rows = db.execute(query.bindparams(ids=tuple(project_ids))).fetchall()
    result = {}
    for r in rows:
        result[r[0]] = {
            "assigned_at": _iso_utc(r[1]),
            "started_at": _iso_utc(r[2]),
            "completed_at": _iso_utc(r[3]),
            "completed_steps": None,
        }
    # Steps actually completed (one 'step_done' record per finished step, details.status = e.g. 'URL Linked').
    # Projects without any such record were processed before per-step tracking: leave None.
    done_rows = (
        db.query(WebPdfHistory.project_id, WebPdfHistory.details)
        .filter(WebPdfHistory.project_id.in_(project_ids), WebPdfHistory.result_type == STEP_DONE)
        .all()
    )
    for pid, details in done_rows:
        st = (details or {}).get("status") if isinstance(details, dict) else None
        if st and pid in result:
            steps = result[pid]["completed_steps"] or []
            if st not in steps:
                steps.append(st)
            result[pid]["completed_steps"] = steps
    return result


STEP_DONE = "step_done"

# Carried over for projects started before per-step tracking. Only the automatic / check steps:
# link steps are also logged by Analyze runs (even just opening a step), so their history does
# not prove they were applied; they count once they are applied from now on.
_LEGACY_STEP_STATUS = (
    ("merge", "Merged"), ("trim", "Trimmed"), ("fonts_check", "Fonts Checked"),
    ("security_check", "Security Checked"),
)


def reset_steps_done(db: Session, project_id: int) -> None:
    """Forget completed steps (a fresh merge starts the workflow again)."""
    db.query(WebPdfHistory).filter(
        WebPdfHistory.project_id == project_id, WebPdfHistory.result_type == STEP_DONE
    ).delete(synchronize_session=False)
    db.flush()


def mark_step_done(db: Session, project_id: int, status: str, user_id: Optional[int] = None,
                   username: Optional[str] = None, carry_over_history: bool = True) -> None:
    """Remember that a workflow step really finished (used for the step ticks in the UI)."""
    already_tracked = db.query(WebPdfHistory.id).filter(
        WebPdfHistory.project_id == project_id, WebPdfHistory.result_type == STEP_DONE
    ).first() is not None
    if not already_tracked and carry_over_history:
        # Project started before per-step tracking: carry over the steps its history shows it ran.
        ran = {r[0] for r in db.query(WebPdfHistory.result_type)
               .filter(WebPdfHistory.project_id == project_id).distinct().all()}
        for rtype, st in _LEGACY_STEP_STATUS:
            if rtype in ran and st != status:
                db.add(WebPdfHistory(
                    project_id=project_id, result_type=STEP_DONE, merge_status="success",
                    created_at=datetime.now(timezone.utc), details={"status": st, "legacy": True},
                ))
    db.add(WebPdfHistory(
        project_id=project_id,
        changed_by_id=user_id,
        changed_by_username=username,
        result_type=STEP_DONE,
        created_at=datetime.now(timezone.utc),
        merge_status="success",
        details={"status": status},
    ))
    db.flush()  # the session does not autoflush: make this visible to the next check


_pdf_info_cache: dict[str, tuple] = {}  # path -> (mtime, size, pages)
_pdf_info_pending: set[str] = set()


def _count_pages_background(path: str, mtime: float, size: int) -> None:
    """Count pages off the request thread, keep it in memory and in a small file next to the PDF."""
    import json, threading

    def work():
        try:
            import fitz
            with fitz.open(path) as doc:
                pages = len(doc)
            _pdf_info_cache[path] = (mtime, size, pages)
            with open(path + ".info.json", "w", encoding="utf-8") as f:
                json.dump({"mtime": mtime, "size": size, "pages": pages}, f)
        except Exception:
            pass
        finally:
            _pdf_info_pending.discard(path)

    if path in _pdf_info_pending:
        return
    _pdf_info_pending.add(path)
    threading.Thread(target=work, daemon=True).start()


def _pdf_info(folder: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """(total_pages, size_bytes) of the project's output.pdf. Never opens the PDF on the request:
    the page count comes from memory or the saved '.info.json'; if unknown it is counted in the
    background and shown on the next load."""
    import json, os
    if not folder:
        return None, None
    path = os.path.join(folder, "output.pdf")
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    cached = _pdf_info_cache.get(path)
    if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
        return cached[2], st.st_size
    try:
        with open(path + ".info.json", encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("mtime") == st.st_mtime and saved.get("size") == st.st_size:
            _pdf_info_cache[path] = (st.st_mtime, st.st_size, saved.get("pages"))
            return saved.get("pages"), st.st_size
    except Exception:
        pass
    _count_pages_background(path, st.st_mtime, st.st_size)
    return None, st.st_size


def _serialize(p: WebPdfProject, meta: Optional[dict[str, Optional[str]]] = None) -> dict[str, Any]:
    total_pages, size_bytes = _pdf_info(p.folder_name)
    return {
        "total_pages": total_pages,
        "size_bytes": size_bytes,
        "id": p.id,
        "client": p.client,
        "client_code": p.client_code,
        "project_name": p.project_name,
        "folder_name": p.folder_name,
        "pdf_path": p.pdf_path,
        "total_files": p.total_files,
        "status": p.status,
        "validation_status": p.validation_status,
        "latest_validation_file": p.latest_validation_file,
        "assignee": p.assignee,
        "uploaded_by_id": p.uploaded_by_id,
        "uploaded_at": _iso_utc(p.uploaded_at),
        "updated_at": _iso_utc(p.updated_at),
        "assigned_at": meta.get("assigned_at") if meta else None,
        "started_at": meta.get("started_at") if meta else None,
        "completed_at": meta.get("completed_at") if meta else None,
        "completed_steps": meta.get("completed_steps") if meta else None,
    }


def list_projects(db: Session) -> list[dict[str, Any]]:
    rows = (
        db.query(WebPdfProject)
        .filter(WebPdfProject.is_deleted.is_(False))
        .order_by(WebPdfProject.uploaded_at.desc())
        .all()
    )
    p_ids = [p.id for p in rows]
    meta_map = _get_project_timeline_meta(db, p_ids)
    return [_serialize(p, meta_map.get(p.id)) for p in rows]


def get_project_by_id(db: Session, project_id: int) -> Optional[dict[str, Any]]:
    p = (
        db.query(WebPdfProject)
        .filter(WebPdfProject.id == project_id, WebPdfProject.is_deleted.is_(False))
        .first()
    )
    if not p:
        return None
    meta_map = _get_project_timeline_meta(db, [p.id])
    return _serialize(p, meta_map.get(p.id))


def get_project_by_folder(db: Session, folder_name: str) -> Optional[WebPdfProject]:
    return (
        db.query(WebPdfProject)
        .filter(WebPdfProject.folder_name == folder_name, WebPdfProject.is_deleted.is_(False))
        .first()
    )


def create_project(
    db: Session,
    *,
    client: str,
    client_code: Optional[str],
    project_name: str,
    folder_name: str,
    pdf_path: str,
    total_files: int,
    user_id: Optional[int],
    assignee: Optional[str] = None,
) -> dict[str, Any]:
    # Purge any old soft-deleted project records matching folder_name or project_name
    db.query(WebPdfProject).filter(
        (WebPdfProject.folder_name == folder_name) | (WebPdfProject.project_name == project_name),
        WebPdfProject.is_deleted.is_(True),
    ).delete(synchronize_session=False)

    now = datetime.now(timezone.utc)
    project = WebPdfProject(
        client=client,
        client_code=client_code,
        project_name=project_name,
        folder_name=folder_name,
        pdf_path=pdf_path,
        total_files=total_files,
        status="Active",
        validation_status=None,
        assignee=assignee,
        uploaded_by_id=user_id,
        uploaded_at=now,
        updated_at=now,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return _serialize(project)


def update_project(
    db: Session,
    project_id: int,
    *,
    assignee: Optional[str] = None,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    p = (
        db.query(WebPdfProject)
        .filter(WebPdfProject.id == project_id, WebPdfProject.is_deleted.is_(False))
        .first()
    )
    if not p:
        return None
    if assignee is not None:
        target_val = assignee if assignee != "" else None
        if p.assignee != target_val:
            history = WebPdfHistory(
                project_id=p.id,
                changed_by_id=user_id,
                changed_by_username=username,
                old_assignee=p.assignee,
                new_assignee=target_val,
                result_type="assignee_change",
                created_at=datetime.now(timezone.utc),
            )
            db.add(history)
            p.assignee = target_val
    db.commit()
    db.refresh(p)
    return _serialize(p)


def soft_delete_project(db: Session, *, project_id: int) -> bool:
    p = (
        db.query(WebPdfProject)
        .filter(WebPdfProject.id == project_id, WebPdfProject.is_deleted.is_(False))
        .first()
    )
    if p is None:
        return False
    p.is_deleted = True
    db.commit()
    return True


def hard_delete_project(db: Session, *, project_id: int) -> bool:
    p = (
        db.query(WebPdfProject)
        .filter(WebPdfProject.id == project_id)
        .first()
    )
    if p is None:
        return False
    db.delete(p)
    db.commit()
    return True


def record_step_completion(
    db: Session,
    *,
    project_id: int,
    step_name: str,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    status: str = "success",
    details: Optional[dict] = None,
) -> WebPdfHistory:
    """Record completion of any workflow step with analysis details."""
    history = WebPdfHistory(
        project_id=project_id,
        changed_by_id=user_id,
        changed_by_username=username,
        result_type=step_name,
        created_at=datetime.now(timezone.utc),
        merge_status=status,
        details=details,
    )
    db.add(history)
    db.commit()
    db.refresh(history)
    return history


def record_merge_history(
    db: Session,
    *,
    project_id: int,
    user_id: Optional[int],
    username: Optional[str],
    merged_files: list,
    merged_output_path: str,
    total_pages: int,
    merge_status: str,
    details: Optional[dict] = None,
) -> WebPdfHistory:
    history = WebPdfHistory(
        project_id=project_id,
        changed_by_id=user_id,
        changed_by_username=username,
        result_type="merge",
        created_at=datetime.now(timezone.utc),
        merged_files=merged_files,
        merged_output_path=merged_output_path,
        total_pages=total_pages,
        merge_status=merge_status,
        details=details,
    )
    db.add(history)
    db.commit()
    db.refresh(history)
    return history

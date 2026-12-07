from app.core.celery_app import celery_app
from docx import Document
import lxml.etree as ET
import os

@celery_app.task(acks_late=True)
def process_document(file_path: str, project_id: int):
    """
    Background task to process uploaded docx files.
    Demonstrates python-docx and lxml usage.
    """
    try:
        if not os.path.exists(file_path):
            return {"status": "failed", "error": "File not found"}

        # 1. Read DOCX
        doc = Document(file_path)
        
        # 2. Extract Metadata (Mocking complex logic)
        word_count = sum(len(p.text.split()) for p in doc.paragraphs)
        
        # 3. XML Processing (Mocking JATS/BITS generation)
        # In a real scenario, this would convert docx content to XML
        root = ET.Element("article")
        meta = ET.SubElement(root, "front")
        ET.SubElement(meta, "word-count").text = str(word_count)
        
        xml_content = ET.tostring(root, pretty_print=True).decode()
        
        # Return result (in production, save this to DB)
        return {
            "status": "completed", 
            "project_id": project_id, 
            "word_count": word_count,
            "preview_xml": xml_content
        }
    except Exception as e:
        return {"status": "failed", "error": str(e)}


@celery_app.task(acks_late=True)
def run_post_prod_conversion_task(chapter_id: int, job_id: int | None = None):
    """
    Background task to run post-production InDesign/PDF conversion sequentially
    using a Redis lock.
    """
    import redis
    import logging
    import time
    from app.core.config import get_settings
    from app.domains.post_prod.word_conversion.converter import run_conversion_background
    from app.database import SessionLocal

    logger = logging.getLogger("app.worker.post_prod")
    settings = get_settings()
    
    redis_client = redis.from_url(settings.REDIS_URL)
    lock = redis_client.lock("indesign_conversion_lock", timeout=1200)
    
    db = SessionLocal()
    try:
        from app.models import ProcessingJob
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first() if job_id else None
        
        logger.info(f"Task {job_id} entering prioritization lock loop...")
        while True:
            if job:
                db.refresh(job)
                if job.status == "cancelled":
                    logger.info(f"Job {job_id} was cancelled by user. Exiting.")
                    return {"status": "cancelled", "chapter_id": chapter_id}
            
            # Check for higher priority jobs waiting
            higher_job = None
            if job:
                higher_job = db.query(ProcessingJob).filter(
                    ProcessingJob.status.in_(["pending", "processing"]),
                    ProcessingJob.id != job.id,
                    ProcessingJob.process_type.in_([
                        "xml_to_indesign",
                        "post_prod_conversion",
                        "ppd",
                        "reference_validation",
                        "reference_number_validation",
                        "reference_apa_chicago_validation",
                        "reference_report_only",
                        "reference_structuring"
                    ])
                ).filter(
                    (ProcessingJob.priority > job.priority) |
                    ((ProcessingJob.priority == job.priority) & (ProcessingJob.id < job.id))
                ).first()
            
            if higher_job:
                time.sleep(2)
                continue
                
            # Attempt to acquire lock non-blockingly
            acquired = lock.acquire(blocking=False)
            if acquired:
                break
            time.sleep(2)
            
        logger.info(f"Acquired conversion lock. Starting conversion for chapter {chapter_id}")
        run_conversion_background(chapter_id, SessionLocal, job_id)
        return {"status": "completed", "chapter_id": chapter_id}
    except Exception as e:
        logger.exception(f"Error in Celery conversion task for chapter {chapter_id}")
        return {"status": "failed", "error": str(e)}
    finally:
        db.close()
        try:
            lock.release()
            logger.info(f"Released conversion lock for chapter {chapter_id}")
        except Exception:
            pass


@celery_app.task(bind=True, acks_late=True, name="app.core.worker.run_epub_validation_task")
def run_epub_validation_task(
    self,
    folder_name: str,
    epub_folder: str,
    target_file: str | None = None,
    customer: str | None = None,
    category: str | None = None,
    user_id: int | None = None,
    username: str | None = None,
):
    """
    Background Celery task for EPUB validation.

    Runs validate_epub() and streams per-rule progress to Redis so the
    frontend can poll and display 'Currently running: <rule_name>'.
    """
    import json
    import logging
    import redis as redis_lib

    from app.core.config import get_settings
    from app.database import SessionLocal
    from app.domains.post_prod.epub_validator.engine.runner import validate_epub
    from app.domains.post_prod.epub_validator.services import ev_projects_db

    logger = logging.getLogger("app.worker.epub_validator")
    settings = get_settings()
    r = redis_lib.from_url(settings.REDIS_URL)
    task_id = self.request.id
    progress_key = f"epub_progress:{task_id}"

    def _write_progress(info: dict):
        """Write current rule progress to Redis (TTL 10 min)."""
        r.setex(progress_key, 600, json.dumps({"status": "running", **info}))

    logger.info(f"[epub-task] {task_id} starting validation for {folder_name}")

    try:
        result = validate_epub(
            epub_folder=epub_folder,
            folder_name=folder_name,
            target_file=target_file,
            customer=customer,
            category=category,
            progress_callback=_write_progress,
        )

        # Flag ignored issues in the result before saving and returning
        from app.domains.post_prod.epub_validator.router import _flag_ignored_issues
        if isinstance(result, dict):
            result = _flag_ignored_issues(folder_name, result)

        # Save result to DB
        db = SessionLocal()
        try:
            ev_projects_db.save_validation_run(
                db,
                folder_name=folder_name,
                validation_result=result,
                user_id=user_id,
                username=username,
                target_file=target_file,
            )
        finally:
            db.close()

        # Mark completed in Redis
        r.setex(progress_key, 300, json.dumps({"status": "completed"}))
        logger.info(f"[epub-task] {task_id} completed for {folder_name}")
        return result

    except Exception as e:
        logger.exception(f"[epub-task] {task_id} failed for {folder_name}")
        r.setex(progress_key, 300, json.dumps({"status": "failed", "error": str(e)}))
        raise

@celery_app.task(bind=True, acks_late=True, name="app.core.worker.run_xml_conversion_celery_task")
def run_xml_conversion_celery_task(self, project_id: int, job_id: int | None = None):
    """
    Background Celery task for XML Conversion.
    """
    from app.domains.post_prod.xml_conversion.tasks import run_xml_conversion_pipeline
    return run_xml_conversion_pipeline(project_id, job_id)


@celery_app.task(
    bind=True,
    acks_late=True,
    name="app.core.worker.run_language_edit_analysis_bg",
    max_retries=2,
    default_retry_delay=30,
)
def run_language_edit_analysis_bg(self, file_id: int, bg_token: str, user_id: int):
    """Background Celery task for the automatic Spell Check on File Close.

    The HTTP ``enqueue-analyze`` endpoint stamps an initial
    ``langedit_bg:{bg_token}`` entry in Redis with status ``queued`` and
    dispatches this task. We flip it to ``running`` immediately, call
    the existing synchronous analyze pipeline (which already handles
    the (file, rules) content-hash cache, the document-wide dedupe,
    the MW LRU + circuit breaker, and the DB bulk-insert), and then
    write the final ``completed`` / ``failed`` state. The Language
    Review page polls Redis via the status endpoint — it never blocks
    the file-close flow.

    Retries are capped at 2 with a 30-second back-off so an MW outage
    or a transient DB hiccup doesn't leave the user stuck in a
    ``running`` state forever.
    """
    import datetime as _dt
    import json as _json
    import logging as _logging

    import redis as _redis

    from app.core.config import get_settings as _get_settings
    from app.database import SessionLocal as _SessionLocal
    from app.domains.auth.models import User as _User
    from app.domains.processing.language_edit_models import (
        LanguageEditFinding as _LanguageEditFinding,
    )
    from app.routers.language_edit import (
        start_language_edit_analysis as _start_language_edit_analysis,
    )

    _logger = _logging.getLogger("app.celery.run_language_edit_analysis_bg")
    _settings = _get_settings()
    _redis_key = f"langedit_bg:{bg_token}"
    _r = _redis.from_url(getattr(_settings, "REDIS_URL", "redis://redis:6379/0"))

    def _patch_status(update: dict) -> None:
        """Merge-update the Redis status blob. 24-hour TTL so completed
        notifications survive overnight; queued entries never hit the
        TTL because the task flips them inside seconds."""
        try:
            raw = _r.get(_redis_key)
            current = _json.loads(raw) if raw else {}
        except Exception:
            current = {}
        current.update(update)
        try:
            _r.setex(_redis_key, 86400, _json.dumps(current))
        except Exception:
            _logger.warning("Failed to persist bg status for %s", bg_token, exc_info=True)

    _patch_status({
        "status": "running",
        "started_at": _dt.datetime.utcnow().isoformat() + "Z",
    })

    db = _SessionLocal()
    try:
        user = db.query(_User).filter(_User.id == user_id).first()
        if user is None:
            _patch_status({
                "status": "failed",
                "error": f"User {user_id} not found.",
                "completed_at": _dt.datetime.utcnow().isoformat() + "Z",
            })
            return {"ok": False, "error": "user_not_found"}

        # The sync endpoint handles file resolution, auth, cache
        # lookup, and the full paragraph loop. We invoke it as a
        # plain function so there's zero duplication of the analyze
        # body — the only difference from a regular HTTP call is
        # that we skip the FastAPI layer and feed our own session +
        # user in directly.
        response = _start_language_edit_analysis(file_id, db=db, current_user=user)

        job_id = response.get("job_id") if isinstance(response, dict) else None
        total_findings = int(response.get("total_findings", 0) if isinstance(response, dict) else 0)
        cached = bool(response.get("cached", False)) if isinstance(response, dict) else False

        typo_count = 0
        if job_id:
            typo_count = (
                db.query(_LanguageEditFinding)
                .filter(
                    _LanguageEditFinding.job_id == job_id,
                    _LanguageEditFinding.category == "typo",
                    _LanguageEditFinding.status == "pending",
                )
                .count()
            )

        _patch_status({
            "status": "completed",
            "job_id": job_id,
            "total_findings": total_findings,
            "typo_findings": typo_count,
            "cached": cached,
            "completed_at": _dt.datetime.utcnow().isoformat() + "Z",
        })
        return {"ok": True, "job_id": job_id, "typo_findings": typo_count}
    except Exception as exc:  # noqa: BLE001 — final guard for user-facing status
        _logger.exception("background spell check failed bg_token=%s", bg_token)
        _patch_status({
            "status": "failed",
            "error": str(exc)[:500] or exc.__class__.__name__,
            "completed_at": _dt.datetime.utcnow().isoformat() + "Z",
        })
        # Only retry transient DB / MW issues, not permission denials.
        if isinstance(exc, (ConnectionError, TimeoutError)):
            try:
                raise self.retry(exc=exc)
            except Exception:
                pass
        return {"ok": False, "error": str(exc)[:200]}
    finally:
        try:
            db.close()
        except Exception:
            pass

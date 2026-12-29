"""Celery tasks for per-client FTPS/FTP auto-fetch and project creation (JSON-backed)."""

import logging

from app.core.celery_app import celery_app
from app.database import SessionLocal
from app.domains.clients.ftp_service import (
    FtpFolderNotFoundError,
    fetch_client_ftp_folders,
    load_ftp_configs,
)

logger = logging.getLogger("app.worker.client_ftp")


@celery_app.task(name="app.domains.clients.tasks.poll_client_ftp_folders")
def poll_client_ftp_folders() -> dict:
    """Poll all enabled client FTP configurations in ftp_configs.json."""
    db = SessionLocal()
    results = []
    try:
        configs = [c for c in load_ftp_configs() if c.get("enabled", True)]
        for cfg in configs:
            try:
                res = fetch_client_ftp_folders(
                    db,
                    client_id=cfg.get("client_id"),
                    client_code=cfg.get("client_code"),
                )
                results.append(res)
            except Exception as exc:
                if isinstance(exc, FtpFolderNotFoundError):
                    logger.error("%s", exc)
                else:
                    logger.exception("Error polling FTP for config %s", cfg.get("client_code") or cfg.get("client_id"))
                results.append(
                    {
                        "client_id": cfg.get("client_id"),
                        "client_code": cfg.get("client_code"),
                        "error": str(exc),
                    }
                )
    finally:
        db.close()
    return {"polled": len(results), "results": results}

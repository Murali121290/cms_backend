from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.domains.auth.security import get_current_user_from_cookie
from app.processing.d2id_revisions import resolve_revision_json_path

router = APIRouter(prefix="/d2id", tags=["d2id Sync"])

SYNC_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "static" / "d2id" / "pdf-xhtml-sync.js"


@router.get("/pdf-xhtml-sync.js", include_in_schema=False)
def get_pdf_xhtml_sync_script():
    """Serve the PDF <-> XHTML sync script used by the proof editor."""
    if not SYNC_SCRIPT_PATH.is_file():
        raise HTTPException(status_code=404, detail="pdf-xhtml-sync.js not found")
    return FileResponse(
        path=str(SYNC_SCRIPT_PATH),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/revisions/{rev}.json")
def get_d2id_revision_json(
    rev: str,
    user=Depends(get_current_user_from_cookie),
):
    """Serve a saved d2id revision.json map by revision ID for PDF <-> XHTML sync."""
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    rev_path = resolve_revision_json_path(rev)
    if rev_path is None:
        raise HTTPException(status_code=404, detail=f"Revision '{rev}' not found")

    return FileResponse(
        path=str(rev_path),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )

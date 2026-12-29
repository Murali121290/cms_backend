"""FTPS/FTP folder fetcher and auto-project creator backed by JSON config."""

from __future__ import annotations

import ftplib
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.clients.models import Client
from app.domains.projects.service import create_project_with_initial_files

logger = logging.getLogger("app.clients.ftp")

FTP_CONFIG_PATH = Path(__file__).resolve().parent / "ftp_configs.json"
FTP_STATE_PATH = Path(getattr(get_settings(), "UPLOAD_DIR", "data/cms_runtime_data/uploads")) / "ftp_processed.json"


class FtpFolderNotFoundError(RuntimeError):
    """The configured `remote_folder` is missing or not accessible on the FTP server."""


def load_ftp_configs(config_path: Path = FTP_CONFIG_PATH) -> list[dict[str, Any]]:
    """Load per-client FTP configurations from JSON."""
    if not config_path.exists():
        return []
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return list(data.get("clients") or [])


def save_ftp_configs(configs: list[dict[str, Any]], config_path: Path = FTP_CONFIG_PATH) -> None:
    """Persist per-client FTP configurations to JSON."""
    config_path.write_text(json.dumps({"clients": configs}, indent=2), encoding="utf-8")


def _load_processed_state(state_path: Path = FTP_STATE_PATH) -> dict[str, list[dict[str, Any]]]:
    if not state_path.exists():
        return {}
    return json.loads(state_path.read_text(encoding="utf-8"))


def _save_processed_state(state: dict[str, list[dict[str, Any]]], state_path: Path = FTP_STATE_PATH) -> None:
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def slugify_folder_name(folder_name: str) -> str:
    """Convert a remote folder name like 'De Bruin' into 'de_bruin'."""
    slug = re.sub(r"[^a-z0-9]+", "_", (folder_name or "").strip().lower()).strip("_")
    return slug or "project"


def build_project_code(folder_name: str, now: datetime | None = None) -> str:
    """Build project code `{folder_slug}_{DDMMYYYY}` (e.g. `de_bruin_28122026`)."""
    dt = now or datetime.now()
    return f"{slugify_folder_name(folder_name)}_{dt.strftime('%d%m%Y')}"


def _normalize_host(host: str) -> tuple[str, bool | None]:
    """Strip scheme from host and infer TLS if ftps:// is specified."""
    raw = (host or "").strip()
    if raw.lower().startswith("ftps://"):
        return raw[7:].rstrip("/"), True
    if raw.lower().startswith("ftp://"):
        return raw[6:].rstrip("/"), False
    return raw.rstrip("/"), None


class _ResumedFTP_TLS(ftplib.FTP_TLS):
    """FTP_TLS subclass that reuses the control connection's TLS session on data sockets."""

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,
            )
        return conn, size


def _connect_ftp(config: dict[str, Any], timeout: int = 30) -> ftplib.FTP:
    """Open an authenticated FTP or FTPS connection."""
    clean_host, inferred_tls = _normalize_host(config.get("host", ""))
    use_tls = config.get("use_tls", True) if inferred_tls is None else inferred_tls
    port = int(config.get("port") or 21)

    if use_tls:
        ftp: ftplib.FTP = _ResumedFTP_TLS(timeout=timeout)
        ftp.connect(clean_host, port)
        ftp.login(config["username"], config["password"])
        ftp.prot_p()
    else:
        ftp = ftplib.FTP(timeout=timeout)
        ftp.connect(clean_host, port)
        ftp.login(config["username"], config["password"])
    return ftp


def _list_subfolders(ftp: ftplib.FTP, remote_folder: str) -> list[str]:
    """Return immediate subdirectory names inside `remote_folder`."""
    ftp.cwd(remote_folder or "/")
    subfolders: list[str] = []

    try:
        for name, facts in ftp.mlsd():
            if name in (".", ".."):
                continue
            if facts.get("type") == "dir":
                subfolders.append(name)
        return sorted(subfolders)
    except Exception:
        pass

    entries = ftp.nlst()
    base = ftp.pwd()
    for entry in entries:
        name = os.path.basename(entry.rstrip("/"))
        if not name or name in (".", ".."):
            continue
        try:
            ftp.cwd(name)
            ftp.cwd(base)
            subfolders.append(name)
        except ftplib.error_perm:
            continue
    return sorted(subfolders)


def _download_ftp_tree(ftp: ftplib.FTP, remote_dir: str, local_dir: Path) -> list[Path]:
    """Recursively download all files from `remote_dir` into `local_dir`."""
    local_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    prev_cwd = ftp.pwd()
    ftp.cwd(remote_dir)

    items: list[tuple[str, str]] = []
    try:
        for name, facts in ftp.mlsd():
            if name in (".", ".."):
                continue
            items.append((name, facts.get("type", "file")))
    except Exception:
        for entry in ftp.nlst():
            name = os.path.basename(entry.rstrip("/"))
            if name in (".", ".."):
                continue
            try:
                ftp.cwd(name)
                ftp.cwd(remote_dir)
                items.append((name, "dir"))
            except ftplib.error_perm:
                items.append((name, "file"))

    for name, item_type in items:
        local_target = local_dir / name
        if item_type == "dir":
            downloaded.extend(_download_ftp_tree(ftp, f"{remote_dir.rstrip('/')}/{name}", local_target))
        else:
            with open(local_target, "wb") as f:
                ftp.retrbinary(f"RETR {name}", f.write)
            downloaded.append(local_target)

    ftp.cwd(prev_cwd)
    return downloaded


def _find_po_file(files: list[Path]) -> Path | None:
    """Locate a Transmittal Form / PO Excel file inside downloaded files."""
    xlsx_files = [p for p in files if p.suffix.lower() in (".xlsx", ".xls")]
    for p in xlsx_files:
        if "transmittal" in p.name.lower():
            return p
    return xlsx_files[0] if xlsx_files else None


def _zip_directory(source_dir: Path, zip_path: Path) -> Path:
    """Create a ZIP archive of `source_dir` contents at `zip_path`."""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in source_dir.rglob("*"):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.relative_to(source_dir))
    return zip_path


def _resolve_client(db: Session, config: dict[str, Any]) -> Client:
    """Find the Client row matching `client_id` or `client_code`."""
    if config.get("client_id"):
        client = db.query(Client).filter(Client.id == int(config["client_id"])).first()
        if client:
            return client
    code = (config.get("client_code") or "").strip()
    if code:
        client = (
            db.query(Client)
            .filter(
                (Client.division.ilike(code))
                | (Client.company.ilike(f"%{code}%"))
                | (Client.name_company.ilike(f"%{code}%"))
            )
            .first()
        )
        if client:
            return client
    raise ValueError(f"Client not found for FTP config (client_id={config.get('client_id')}, client_code={code})")


def _create_ma_first_project_from_folder(
    db: Session,
    client: Client,
    folder_name: str,
    downloaded_dir: Path,
    downloaded_files: list[Path],
) -> tuple[int, str]:
    """Zip the downloaded folder and create an MA First project."""
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_DIR", "uploads")
    client_label = client.name_company or client.company or f"Client_{client.id}"
    project_code = build_project_code(folder_name)

    db_project = create_project_with_initial_files(
        db=db,
        title=folder_name,
        code=project_code,
        client_name=client_label,
        xml_standard="BITS",
        chapter_count=0,
        files=None,
        upload_dir=upload_dir,
        skip_planning=False,
        ma_first=True,
    )
    db_project.client_id = client.id

    inputs_dir = Path(upload_dir) / client_label / project_code / "Inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    zip_filename = f"{project_code}.zip"
    zip_dest = inputs_dir / zip_filename
    _zip_directory(downloaded_dir, zip_dest)

    po_file = _find_po_file(downloaded_files)
    if po_file is not None:
        po_dir = Path(upload_dir) / client_label / project_code / "po"
        po_dir.mkdir(parents=True, exist_ok=True)
        po_dest = po_dir / po_file.name
        shutil.copy2(po_file, po_dest)
        try:
            from app.domains.projects.po_intake import service as po_intake_service

            po_result = po_intake_service.extract_po(po_dest, po_file.name)
            po_fields = po_result.get("fields") if isinstance(po_result, dict) else {}
            if isinstance(po_fields, dict):
                if po_fields.get("project_title"):
                    db_project.title = po_fields["project_title"]
                for field_name in (
                    "division_code", "customer_contact", "category", "composition",
                    "copyediting_level", "project_manager", "client_project_manager",
                    "sales_person", "priority", "edition", "color", "trim_size",
                    "copyright_year", "manuscript_pages", "estimated_pages",
                    "isbn_no", "eisbn_no", "billing_location", "billing_type",
                    "project_type", "alt_text", "accessibility", "due_date",
                ):
                    val = po_fields.get(field_name)
                    if val is not None and val != "" and hasattr(db_project, field_name):
                        setattr(db_project, field_name, val)
                if not db_project.customer_contact:
                    db_project.customer_contact = (
                        po_fields.get("client_project_manager")
                        or client.email
                        or client.company
                    )
            fd = dict(db_project.file_details or {}) if isinstance(db_project.file_details, dict) else {}
            fd["po_extraction"] = po_result
            fd["po_file"] = po_file.name
            db_project.file_details = fd
            db.commit()
        except Exception as exc:
            logger.warning("PO extraction failed for %s: %s", po_file.name, exc)

    from starlette.datastructures import UploadFile
    from app.services import ma_intake

    ma_due = ma_intake.fixed_ma_due_iso()
    with open(zip_dest, "rb") as zf:
        upload = UploadFile(file=zf, filename=zip_filename)
        ma_intake.ingest_inputs_for_ma(
            db,
            db_project,
            uploads=[upload],
            chapter_label="Inputs",
            chapter_title="Project Input",
            ma_due_str=ma_due,
            uploaded_by_id=None,
            actor_username="ftp_auto_fetch",
            commit=True,
        )

    db.refresh(db_project)
    return db_project.id, project_code


def fetch_client_ftp_folders(
    db: Session,
    client_id: int | None = None,
    client_code: str | None = None,
) -> dict[str, Any]:
    """Poll a client's FTP folder from JSON config and auto-create MA First projects."""
    configs = load_ftp_configs()
    config = next(
        (
            c
            for c in configs
            if (client_id is not None and c.get("client_id") == client_id)
            or (client_code and (c.get("client_code") or "").lower() == client_code.lower())
        ),
        None,
    )
    if not config:
        raise ValueError(f"No FTP configuration found in ftp_configs.json for client_id={client_id}, client_code={client_code}")

    client = _resolve_client(db, config)
    state_key = str(client.id)
    state = _load_processed_state()
    client_history = state.get(state_key, [])
    already_processed = {row["folder_name"] for row in client_history if row.get("status") == "created"}

    created_projects: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    ftp = _connect_ftp(config)
    try:
        remote_root = config.get("remote_folder") or "/"
        try:
            ftp.cwd(remote_root)
        except ftplib.error_perm as exc:
            if not str(exc).startswith("550"):
                raise
            raise FtpFolderNotFoundError(
                f"FTP folder '{remote_root}' for client {config.get('client_code') or client.id} "
                f"not found or not accessible; check remote_folder in the FTP config (server said: {exc})"
            ) from exc
        subfolders = _list_subfolders(ftp, remote_root)
        for folder_name in subfolders:
            if folder_name in already_processed:
                continue
            with tempfile.TemporaryDirectory(prefix="cms_ftp_") as tmp_dir:
                local_folder = Path(tmp_dir) / folder_name
                try:
                    remote_sub = f"{remote_root.rstrip('/')}/{folder_name}"
                    files = _download_ftp_tree(ftp, remote_sub, local_folder)
                    project_id, project_code = _create_ma_first_project_from_folder(
                        db=db,
                        client=client,
                        folder_name=folder_name,
                        downloaded_dir=local_folder,
                        downloaded_files=files,
                    )
                    client_history.append(
                        {
                            "folder_name": folder_name,
                            "project_id": project_id,
                            "project_code": project_code,
                            "status": "created",
                            "processed_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    created_projects.append(
                        {"folder": folder_name, "project_id": project_id, "project_code": project_code}
                    )
                except Exception as exc:
                    db.rollback()
                    logger.exception("Failed processing FTP folder '%s' for client %s", folder_name, client.id)
                    client_history.append(
                        {
                            "folder_name": folder_name,
                            "status": "failed",
                            "error_message": str(exc),
                            "processed_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    errors.append({"folder": folder_name, "error": str(exc)})
    finally:
        try:
            ftp.quit()
        except Exception:
            pass

    state[state_key] = client_history
    _save_processed_state(state)

    return {
        "client_id": client.id,
        "client_code": config.get("client_code"),
        "created": created_projects,
        "errors": errors,
    }

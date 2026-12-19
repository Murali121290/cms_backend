"""Old Word .doc → .docx with LibreOffice (headless), for books such as Gomella (114 .doc topic files).

All files of one upload go through a single soffice run (start-up is the slow part). The originals are
never changed; a file LibreOffice cannot convert is reported, not fatal.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger("app.post_prod.ec_tool")


def available() -> bool:
    return bool(shutil.which("soffice") or shutil.which("libreoffice"))


def doc_to_docx(items: list[tuple[str, bytes]], timeout: int = 900) -> tuple[list[tuple[str, bytes]], list[str]]:
    """[(rel 'x/y.doc', bytes)] → ([(rel 'x/y.docx', bytes)], [error messages])."""
    if not items:
        return [], []
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return [], [f"{rel}: .doc files cannot be converted on this server (LibreOffice is not installed)" for rel, _ in items]
    out: list[tuple[str, bytes]] = []
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ec_doc_") as td:
        src, dst = Path(td) / "in", Path(td) / "out"
        src.mkdir()
        dst.mkdir()
        names = {}
        for k, (rel, data) in enumerate(items):
            ext = ".rtf" if rel.lower().endswith(".rtf") else ".doc"  # .rtf art manuscripts too (Barnum ch_5_art_ms.rtf)
            p = src / f"f{k:04d}{ext}"  # flat, unique, ASCII names: LibreOffice is picky about paths
            p.write_bytes(data)
            names[p.stem] = rel
        try:
            subprocess.run(
                [soffice, "--headless", "--nologo", "--norestore", f"-env:UserInstallation=file://{td}/profile",
                 "--convert-to", "docx:MS Word 2007 XML", "--outdir", str(dst), *sorted(str(p) for p in src.iterdir())],
                capture_output=True, timeout=timeout, env={**os.environ, "HOME": td},
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("EC Tool .doc conversion failed: %s", exc)
            return [], [f".doc conversion stopped: {exc}"]
        for stem, rel in names.items():
            q = dst / f"{stem}.docx"
            if q.exists() and q.stat().st_size:
                out.append((os.path.splitext(rel)[0] + ".docx", q.read_bytes()))
            else:
                errors.append(f"{rel}: LibreOffice could not convert this file")
    return out, errors

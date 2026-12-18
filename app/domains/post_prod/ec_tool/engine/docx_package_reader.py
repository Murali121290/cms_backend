# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Read a DOCX package as a ZIP archive without modifying it."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .models import InvalidDocxError, PasswordProtectedError
from ._log import get_logger


LOGGER = get_logger("docx_package_reader")


class DocxPackageReader:
    """Open a DOCX file and expose its XML parts.

    The reader never writes back to the archive. Callers should use it as a
    context manager so the ZIP handle is closed.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._archive = None

    def __enter__(self) -> "DocxPackageReader":
        self.open()
        return self

    def __exit__(self, *exc_info) -> None:  # RECON? exact __exit__ signature not shown
        self.close()

    def open(self) -> None:
        # (line 34: docstring, not recoverable)
        if not self.path.is_file():
            raise InvalidDocxError(f"Word document does not exist: {self.path}")
        if self.path.suffix.lower() != ".docx":
            raise InvalidDocxError(f"Not a DOCX document: {self.path.name}")
        try:
            self._archive = zipfile.ZipFile(self.path, "r")
        except zipfile.BadZipFile as exc:
            raise InvalidDocxError(f"File is not a valid DOCX package: {self.path.name}") from exc
        self._validate()
        LOGGER.info("DOCX package loaded: %s", self.path.name)

    def close(self) -> None:
        if self._archive is not None:
            self._archive.close()
            self._archive = None

    @property
    def archive(self) -> zipfile.ZipFile:
        if self._archive is None:
            raise InvalidDocxError(f"DOCX package is not open: {self.path.name}")
        return self._archive

    def list_parts(self) -> list[str]:
        return self.archive.namelist()

    def read(self, name: str) -> bytes | None:
        try:
            return self.archive.read(name)
        except KeyError:
            return None

    def part_names(self, pattern_prefix: str, suffix: str = ".xml") -> list[str]:
        prefix = pattern_prefix.lower()
        names = []
        for name in self.list_parts():
            lowered = name.lower()
            if lowered.startswith(prefix) and lowered.endswith(suffix):
                names.append(name)
        return names

    def _validate(self) -> None:
        names = set(self.list_parts())
        has_document = "word/document.xml" in names
        encrypted = not has_document and (
            "EncryptionInfo" in names
            or "EncryptedPackage" in names
            or any(name.lower().startswith("encrypt") for name in names)
        )
        if encrypted:
            raise PasswordProtectedError(
                f"Document is password-protected and cannot be read: {self.path.name}"
            )
        if "[Content_Types].xml" not in names:
            raise InvalidDocxError(f"DOCX package is missing [Content_Types].xml: {self.path.name}")
        if not has_document:
            raise InvalidDocxError(f"DOCX package is missing word/document.xml: {self.path.name}")

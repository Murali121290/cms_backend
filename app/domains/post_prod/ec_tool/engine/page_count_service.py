# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Calculate rendered page counts with Microsoft Word.

Word is optional at runtime. When COM automation is unavailable, times out, or
fails, the service can return the stored ``docProps/app.xml`` page count and
marks that value as possibly outdated. Counts come from Print Layout. A hidden
Word instance otherwise stays in Reading view, whose page count is larger than
the printed document. Page counts are calculated one document at a time on a
single Word instance.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from .models import PageCountResult
from ._log import get_logger


LOGGER = get_logger("page_count_service")
WD_DO_NOT_SAVE_CHANGES = 0
WD_STATISTIC_PAGES = 2
WD_PRINT_VIEW = 3


class PageCountService:
    """Own one hidden Word instance and count pages sequentially."""

    def __init__(self, timeout_seconds: int = 120, allow_fallback: bool = True) -> None:
        self.timeout_seconds = float(timeout_seconds) if float(timeout_seconds) > 0 else 120.0
        self.allow_fallback = allow_fallback
        self._word = None
        self._pid = None
        self._com_ready = False

    def __enter__(self) -> "PageCountService":
        return self

    def __exit__(self, *_args) -> None:  # RECON? exact parameter names not visible in disassembly
        self.close()

    def page_count(self, path: Path | str, fallback_pages: int | None = None) -> PageCountResult:
        # RECON? line 44 unused (docstring absent from co_consts; probably a comment)
        document_path = Path(path)
        try:
            value = self._compute(document_path)
            if value is None or int(value) < 0:
                raise RuntimeError("Microsoft Word did not return a page count.")
            LOGGER.info("Page count calculated for %s: %s", document_path.name, int(value))
            return PageCountResult(value=int(value), source="word_com")
        except Exception as exc:
            LOGGER.warning("Page count failed for %s: %s", document_path.name, exc)
            self.close()
            return self._fallback(fallback_pages, exc)

    def close(self) -> None:
        word = self._word
        self._word = None
        self._pid = None
        if word is not None:
            try:
                word.Quit()
            except Exception:
                LOGGER.warning("Microsoft Word could not be closed cleanly.")
        if self._com_ready:
            try:
                _load_com()[0].CoUninitialize()
            except Exception:
                LOGGER.warning("COM library could not be uninitialized.")
            self._com_ready = False

    def _compute(self, path: Path) -> int:
        self._ensure_word()
        done = threading.Event()

        def watchdog() -> None:
            if not done.wait(self.timeout_seconds):
                LOGGER.error("Page count timed out after %s seconds for %s", self.timeout_seconds, path.name)
                self._terminate_word_process()

        watcher = threading.Thread(target=watchdog, name="word-page-count-timeout", daemon=True)
        watcher.start()
        document = None
        try:
            document = self._word.Documents.Open(
                FileName=str(path.resolve()),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
            )
            return self._rendered_page_count(document)
        finally:
            done.set()
            if document is not None:
                try:
                    document.Close(SaveChanges=WD_DO_NOT_SAVE_CHANGES)
                except Exception:
                    LOGGER.warning("Word document could not be closed: %s", path.name)

    def _rendered_page_count(self, document) -> int:
        # Lines 103-108 in the original are not represented in bytecode (comments).
        try:
            document.ActiveWindow.View.Type = WD_PRINT_VIEW
        except Exception:
            LOGGER.debug("Word could not switch to print layout before counting pages.")
        document.Repaginate()
        try:
            pages = int(document.ActiveWindow.ActivePane.Pages.Count)
            if pages > 0:
                return pages
        except Exception:
            LOGGER.debug("Print-layout page collection was unavailable.")
        return int(document.ComputeStatistics(WD_STATISTIC_PAGES))

    def _ensure_word(self) -> None:
        if self._word is not None:
            return
        pythoncom, win32 = _load_com()
        pythoncom.CoInitialize()
        self._com_ready = True
        word = win32.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        try:
            word.ScreenUpdating = False
        except Exception:
            LOGGER.debug("Word.ScreenUpdating could not be disabled.")
        self._word = word
        self._pid = _process_id(word)
        LOGGER.info("Microsoft Word started for page counting.")

    def _terminate_word_process(self) -> None:
        pid = self._pid
        self._word = None
        self._pid = None
        if not pid:
            return
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True,
            check=False,
        )

    def _fallback(self, fallback_pages: int | None, exc: Exception) -> PageCountResult:
        if self.allow_fallback and fallback_pages is not None:
            warning = "Page count was read from stored document properties and may be outdated."
            LOGGER.warning(warning)
            return PageCountResult(value=fallback_pages, source="app_xml", warning=warning)
        warning = "Page count could not be obtained reliably and is reported as N/A."
        LOGGER.warning("%s (%s)", warning, exc)
        return PageCountResult(value=None, source=None, warning=warning)


def _load_com():
    # Line 162 unused (comment).
    import pythoncom
    import win32com.client

    return pythoncom, win32com.client


def _process_id(word) -> int | None:
    try:
        import win32process

        _thread_id, pid = win32process.GetWindowThreadProcessId(int(word.Hwnd))
        return int(pid)
    except Exception:
        return None

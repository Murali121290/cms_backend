import io
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from app.core.config import get_settings
from app.integrations.pph.client import PPHClient, PPHClientError
from app.processing.local_reference_fallback import (
    apply_local_bookmarks,
    split_compound_bib_bookmarks,
    strip_citation_semicolon_styling,
    wrap_bib_bookmarks_with_hyperlinks,
)
from app.processing.reference_char_style_applicator import apply_reference_char_styles
from app.processing.reference_qa_analyzer import generate_reference_qa_report_html

# Legacy imports
try:
    from app.processing.legacy import ReferencesStructing
    from app.processing.legacy import Referencenumvalidation
    LEGACY_AVAILABLE = True
except Exception as e:
    logging.getLogger(__name__).warning(f"Legacy reference modules unavailable: {e}")
    LEGACY_AVAILABLE = False

engine_logger = logging.getLogger("app.processing.references_engine")


class ReferencesEngine:
    def process_document(self, file_path: str,
                         run_structuring: bool = False,
                         run_conversion: bool = True,
                         run_num_validation: bool = True,
                         run_apa_validation: bool = True,
                         report_only: bool = False,
                         target_style: str = "Auto",
                         citation_format: str = "auto",
                         run_color_only: bool = False) -> list[str]:
        """
        Runs the Reference processing pipeline via PPH, with a local fallback
        that applies bib_/ref_ bookmarks when PPH is unreachable or disabled.

        run_structuring: Run ReferencesStructing.py (re-formats reference list structure).
        run_conversion:  Run ReferenceConversion.py via Gemini AI (converts APA ↔ AMA).
                         These two are now independent — conversion runs on the original
                         input file regardless of whether structuring is enabled.
        run_color_only:  Step 4 — colour-tag the references without changing their text.
                         Replaces conversion when both are set (same rule as PPH). Falls
                         back to the local copy of PPH's tagger (ref_color_tagging).
        """
        if run_color_only:
            run_conversion = False
            other_steps = run_structuring or run_num_validation or run_apa_validation
        settings = get_settings()

        pph_configured = bool(getattr(settings, "PPH_BASE_URL", None))
        pph_enabled = bool(getattr(settings, "PPH_ENABLED", False))

        if not pph_configured or not pph_enabled:
            reason = "PPH_BASE_URL not configured" if not pph_configured else "PPH_ENABLED=false"
            engine_logger.warning(
                "PPH unavailable (%s); using local bookmark fallback for %s",
                reason, os.path.basename(file_path),
            )
            if run_color_only:
                return self._run_local_color_tagging(file_path, reason, with_bookmarks=other_steps, report_only=report_only)
            return self._run_local_fallback(file_path, reason)

        try:
            return self._run_pph(
                file_path,
                run_structuring=run_structuring,
                run_conversion=run_conversion,
                run_num_validation=run_num_validation,
                run_apa_validation=run_apa_validation,
                report_only=report_only,
                target_style=target_style,
                citation_format=citation_format,
                run_color_only=run_color_only,
            )
        except PPHClientError as e:
            engine_logger.warning(
                "PPH request failed (%s); using local bookmark fallback for %s",
                e, os.path.basename(file_path),
            )
            if run_color_only:
                return self._run_local_color_tagging(
                    file_path, f"PPH error: {e}", with_bookmarks=other_steps, report_only=report_only)
            return self._run_local_fallback(file_path, f"PPH error: {e}")

    # ------------------------------------------------------------------
    # PPH path
    # ------------------------------------------------------------------

    def _run_pph(self, file_path: str, *,
                 run_structuring: bool, run_conversion: bool,
                 run_num_validation: bool, run_apa_validation: bool,
                 report_only: bool, target_style: str, citation_format: str,
                 run_color_only: bool = False) -> list[str]:
        client = PPHClient()
        with open(file_path, "rb") as f:
            files = {
                "files": (
                    os.path.basename(file_path),
                    f.read(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            }

        payload = {
            "report_only":              "true" if report_only else "false",
            "run_validation":           "true" if run_num_validation else "false",
            "run_name_year_validation": "true" if run_apa_validation else "false",
            "run_structuring":          "true" if run_structuring else "false",
            "run_gemini":               "true" if run_conversion else "false",
            "target_style":             target_style,
            "citation_format":          citation_format,
        }
        if run_color_only:
            payload["run_color_only"] = "true"

        engine_logger.info(f"Submitting reference job to PPH for: {os.path.basename(file_path)}")
        engine_logger.info(f"Payload: {payload}")

        zip_bytes = client.submit_and_wait(
            endpoint="/validate",
            files=files,
            data=payload,
        )

        folder = os.path.dirname(file_path)
        generated_files: list[str] = []
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            z.extractall(folder)
            for name in z.namelist():
                full_path = os.path.join(folder, name)
                if os.path.isfile(full_path):
                    generated_files.append(full_path)
                    if full_path.endswith("_Processed.docx"):
                        apply_reference_char_styles(full_path)
                        try:
                            split_compound_bib_bookmarks(full_path)
                        except Exception as split_err:
                            engine_logger.warning(
                                "split_compound_bib_bookmarks failed on PPH output %s: %s",
                                os.path.basename(full_path), split_err,
                            )
                        try:
                            strip_citation_semicolon_styling(full_path)
                        except Exception as strip_err:
                            engine_logger.warning(
                                "strip_citation_semicolon_styling failed on PPH output %s: %s",
                                os.path.basename(full_path), strip_err,
                            )
                        try:
                            wrap_bib_bookmarks_with_hyperlinks(full_path)
                        except Exception as hl_err:
                            engine_logger.warning(
                                "wrap_bib_bookmarks_with_hyperlinks failed on PPH output %s: %s",
                                os.path.basename(full_path), hl_err,
                            )

        if run_color_only:
            self._ensure_pph_color_tagging(file_path, generated_files, report_only)

        # Generate Reference QA Reports for all produced process logs
        try:
            conversion_log = next((p for p in generated_files if p.endswith("_conversion_log.txt")), None)
            num_log = next((p for p in generated_files if p.endswith("_result.html") or (p.endswith("_log.txt") and not p.endswith("_conversion_log.txt"))), None)
            apa_log = next((p for p in generated_files if "apa" in os.path.basename(p).lower() and p.endswith(".txt")), None)

            log_targets = []
            if (run_conversion or run_structuring) and conversion_log:
                log_targets.append((conversion_log, "reference_conversion"))

            if run_num_validation and num_log:
                log_targets.append((num_log, "reference_number_validation"))

            if run_apa_validation and apa_log:
                log_targets.append((apa_log, "reference_apa_validation"))

            # Step 4 gets its own report, next to the validation report (if any)
            if run_color_only:
                color_log = self._process_log(generated_files)
                if color_log:
                    color_report = generate_reference_qa_report_html(
                        file_path, color_log, process_type="reference_color_tagging")
                    if color_report and os.path.exists(color_report) and color_report not in generated_files:
                        generated_files.append(color_report)

            # If no specific flags matched, fallback to available logs
            if not log_targets and not run_color_only:
                if conversion_log:
                    log_targets.append((conversion_log, "reference_conversion"))
                if num_log:
                    log_targets.append((num_log, "reference_number_validation"))
                if apa_log:
                    log_targets.append((apa_log, "reference_apa_validation"))

            # If multiple processes ran, combine into a single Reference QA Report
            if len(log_targets) > 1:
                primary_log = num_log or conversion_log or log_targets[0][0]
                qa_report_path = generate_reference_qa_report_html(file_path, primary_log, process_type="combined")
                if qa_report_path and os.path.exists(qa_report_path) and qa_report_path not in generated_files:
                    generated_files.append(qa_report_path)
            else:
                for lf, p_type in log_targets:
                    qa_report_path = generate_reference_qa_report_html(file_path, lf, process_type=p_type)
                    if qa_report_path and os.path.exists(qa_report_path) and qa_report_path not in generated_files:
                        generated_files.append(qa_report_path)

        except Exception as qa_err:
            engine_logger.warning("Failed to generate Reference QA Report in PPH run: %s", qa_err)

        return generated_files

    # ------------------------------------------------------------------
    # Step 4 — colour tagging
    # ------------------------------------------------------------------

    @staticmethod
    def _process_log(paths: list[str]) -> str | None:
        """PPH's main log (it includes the log of every step)."""
        return next((p for p in paths if p.endswith("_log.txt")
                     and not p.endswith(("_conversion_log.txt", "_fix_log.txt"))), None)

    def _ensure_pph_color_tagging(self, file_path: str, generated_files: list[str], report_only: bool) -> None:
        """A PPH version without Step 4 ignores the flag, and a failed Step 4 is only noted in its log.
        Unless the log confirms the tagging, colour PPH's output (or the input, for report only) here."""
        from app.processing.ref_color_tagging import COLOR_LOG_MARKER, tag_reference_colors

        log_path = self._process_log(generated_files)
        if log_path:
            with open(log_path, encoding="utf-8", errors="replace") as f:
                content = f.read()
            if COLOR_LOG_MARKER in content and "Conversion successful." in content:
                return
        engine_logger.warning("PPH did not confirm Step 4 for %s; colour tagging locally", os.path.basename(file_path))
        base = os.path.splitext(file_path)[0]
        processed = next((p for p in generated_files if p.endswith("_Processed.docx")), None)
        if not log_path:
            log_path = f"{base}_log.txt"
            generated_files.append(log_path)
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "report_only.docx") if report_only else (processed or f"{base}_Processed.docx")
            color_log = tag_reference_colors(processed or file_path, target)
        if not report_only:
            apply_reference_char_styles(target)
            if target not in generated_files:
                generated_files.append(target)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n--- COLOUR TAGGING (STEP 4) — run in the CMS ---\n{color_log}")

    def _run_local_color_tagging(self, file_path: str, reason: str, *,
                                 with_bookmarks: bool, report_only: bool) -> list[str]:
        """Step 4 without PPH. with_bookmarks: Step 1/2 were selected too, so also do what
        _run_local_fallback does for them, on the coloured document."""
        from app.processing.ref_color_tagging import tag_reference_colors

        base = os.path.splitext(file_path)[0]
        processed_path, log_path = f"{base}_Processed.docx", f"{base}_log.txt"
        with tempfile.TemporaryDirectory() as tmp:
            colored = os.path.join(tmp, "colored.docx")
            color_log = tag_reference_colors(file_path, colored)
            if with_bookmarks and not report_only:
                generated = self._run_local_fallback(file_path, reason, source_path=colored)
            else:
                generated = [log_path]
                with open(log_path, "w", encoding="utf-8") as f:
                    f.write(f"Local colour tagging\nreason: {reason}\ninput: {os.path.basename(file_path)}\n")
                if not report_only:
                    apply_reference_char_styles(colored)
                    shutil.copyfile(colored, processed_path)
                    generated.insert(0, processed_path)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n--- COLOUR TAGGING (STEP 4) — run in the CMS ---\n{color_log}")
        try:
            report = generate_reference_qa_report_html(file_path, log_path, process_type="reference_color_tagging")
            if report and os.path.exists(report):
                generated.append(report)
        except Exception as qa_err:
            engine_logger.warning("Failed to generate colour tagging QA report: %s", qa_err)
        return generated

    # ------------------------------------------------------------------
    # Local fallback
    # ------------------------------------------------------------------

    def _run_local_fallback(self, file_path: str, reason: str, source_path: str | None = None) -> list[str]:
        """Produce the same file shape PPH would (`*_Processed.docx` + `*_log.txt`)
        but with bookmarks generated locally by `apply_local_bookmarks`."""
        folder = os.path.dirname(file_path)
        base = os.path.splitext(os.path.basename(file_path))[0]
        processed_path = os.path.join(folder, f"{base}_Processed.docx")
        log_path = os.path.join(folder, f"{base}_log.txt")

        stats = apply_local_bookmarks(source_path or file_path, processed_path)

        try:
            apply_reference_char_styles(processed_path)
        except Exception as style_err:
            engine_logger.warning(
                "apply_reference_char_styles failed on local fallback output: %s", style_err,
            )

        split_stats = {"split_bookmarks": 0, "new_bookmarks": 0, "unmatched_parts": 0}
        try:
            split_stats = split_compound_bib_bookmarks(processed_path)
        except Exception as split_err:
            engine_logger.warning(
                "split_compound_bib_bookmarks failed on local fallback output: %s", split_err,
            )

        semicolons_cleaned = 0
        try:
            semicolons_cleaned = strip_citation_semicolon_styling(processed_path)
        except Exception as strip_err:
            engine_logger.warning(
                "strip_citation_semicolon_styling failed on local fallback output: %s", strip_err,
            )

        hyperlink_stats = {"wrapped": 0, "already_linked": 0, "unresolved": 0}
        try:
            hyperlink_stats = wrap_bib_bookmarks_with_hyperlinks(processed_path)
        except Exception as hl_err:
            engine_logger.warning(
                "wrap_bib_bookmarks_with_hyperlinks failed on local fallback output: %s", hl_err,
            )

        with open(log_path, "w", encoding="utf-8") as f:
            f.write(
                "Local reference-bookmark fallback\n"
                f"reason: {reason}\n"
                f"input: {os.path.basename(file_path)}\n"
                f"output: {os.path.basename(processed_path)}\n"
                f"ref_bookmarks_added: {stats['ref_count']}\n"
                f"bib_bookmarks_added: {stats['bib_matched']}\n"
                f"citations_unmatched: {stats['bib_unmatched']}\n"
                f"compound_bookmarks_split: {split_stats['split_bookmarks']}\n"
                f"sub_bookmarks_created: {split_stats['new_bookmarks']}\n"
                f"unmatched_sub_citations: {split_stats['unmatched_parts']}\n"
                f"semicolons_stripped: {semicolons_cleaned}\n"
                f"citation_hyperlinks_wrapped: {hyperlink_stats['wrapped']}\n"
                f"citation_hyperlinks_already_linked: {hyperlink_stats['already_linked']}\n"
                f"citation_hyperlinks_unresolved: {hyperlink_stats['unresolved']}\n"
            )

        engine_logger.info(
            "Local fallback wrote %s (ref=%d, bib=%d, unmatched=%d)",
            os.path.basename(processed_path),
            stats["ref_count"], stats["bib_matched"], stats["bib_unmatched"],
        )

        qa_report_path = None
        try:
            qa_report_path = generate_reference_qa_report_html(file_path, log_path, process_type="local_fallback")
        except Exception as qa_err:
            engine_logger.warning("Failed to generate Reference QA Report in local fallback: %s", qa_err)

        if qa_report_path and os.path.exists(qa_report_path):
            return [processed_path, log_path, qa_report_path]

        return [processed_path, log_path]

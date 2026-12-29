"""Find and repair chapter DOCX files that the old delta save filled with duplicated text.

Run it on the server AFTER deploying the fixed save code (xhtml_to_docx_delta.py),
otherwise the next editor save damages the files again.

For each Word file (all, one project, or given file ids) the script:

  1. finds the DOCX the editor works on and the HTML of its last save
     (``<dir>/xhtml/<name>.html`` - every editor save writes it);
  2. counts paragraph texts the DOCX holds more often than that HTML;
  3. if there are any, rebuilds the DOCX in the order of the HTML blocks, keeping
     the copy that carries the edits and comments, dropping stale copies
     (app/processing/docx_duplicate_repair.py), then verifies the result block by
     block against the HTML;
  4. with --apply only: archives the current DOCX as a CMS version (Archive/
     <name>_vN.docx, a file_versions row, reason "duplicate-text repair") and
     puts the repaired one in its place, version +1 - like an editor save, so it
     can be undone from the version history.

Files that cannot be repaired safely are only reported, never changed:
  NO_HTML      no saved editor HTML to compare with
  REFUSED      an HTML block had no DOCX match, or a dropped copy held text or a
               comment found nowhere else
  IN_HTML_TOO  the editor HTML itself holds the extra copies (it was rebuilt from
               a damaged DOCX): restore the "last clean version" listed for it
               from the version history, then redo the edits made after it

Safety: dry run by default; --apply writes. Idempotent - a repaired file reports
CLEAN on the next run. Nothing is deleted: every replaced DOCX stays in Archive.

Run (inside the backend container, in /app)::

    python -m app.scripts.fix_duplicate_docx --all                      # report only
    python -m app.scripts.fix_duplicate_docx --project-id 90            # one project
    python -m app.scripts.fix_duplicate_docx --file-id 5358 --file-id 5360
    python -m app.scripts.fix_duplicate_docx --client WKH               # one client's projects
    python -m app.scripts.fix_duplicate_docx --all --apply --csv dup_repair.csv
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

logging.disable(logging.WARNING)

from app.database import SessionLocal  # noqa: E402
import app.models  # noqa: E402,F401  — register all relationship string refs
from app.models import File, FileVersion  # noqa: E402
from app.processing.docx_duplicate_repair import (  # noqa: E402
    duplicate_count,
    repair_docx_from_html,
)


def _resolve(db, f):
    """(docx the editor works on, its cached editor HTML) for a File row."""
    from app.domains.review.service import _get_xhtml_path, resolve_processed_target
    try:
        processed = resolve_processed_target(db, file_id=f.id)["processed_path"]
    except Exception:
        processed = None
    source = processed if processed and os.path.exists(processed) else f.path
    if not source or not os.path.exists(source):
        return None, None
    return source, _get_xhtml_path(source)


def _version_history(db, f, current_path):
    """Per archived version: texts repeated more often than in the oldest version."""
    versions = (db.query(FileVersion).filter(FileVersion.file_id == f.id)
                .order_by(FileVersion.version_num).all())
    paths = [(f"v{v.version_num}", v.path) for v in versions if v.path and os.path.exists(v.path)]
    paths.append((f"v{f.version or '?'} (current)", current_path))
    if len(paths) < 2:
        return [], None
    try:
        base = duplicate_count(paths[0][1])["extra"]
    except Exception:
        return [], None
    rows, last_clean = [], None
    for label, p in paths:
        try:
            ex = duplicate_count(p)["extra"]
            grown = sum(1 for t, (n, _) in ex.items() if n > base.get(t, (1, None))[0])
        except Exception:
            grown = None
        rows.append((label, grown, p))
        if grown == 0 and "current" not in label:
            last_clean = (label, p)
    return rows, last_clean


# Short names people use for a client -> the company name in the clients table
CLIENT_ALIASES = {"wkh": "Wolters Kluwer Health", "wk": "Wolters Kluwer", "lww": "Wolters Kluwer"}


def _client_project_ids(db, names):
    """Ids of projects whose client matches any of ``names`` (company / project client name part, or division code)."""
    from sqlalchemy import or_
    from app.domains.clients.models import Client
    from app.domains.projects.models import Project

    conds = []
    for raw in names:
        n = (raw or "").strip()
        if not n:
            continue
        like = f"%{CLIENT_ALIASES.get(n.lower(), n)}%"
        conds += [Client.name_company.ilike(like), Client.company.ilike(like),
                  Project.client_name.ilike(like), Project.division_code.ilike(n)]
    if not conds:
        return []
    q = (db.query(Project.id, Project.project_code, Project.client_name)
         .outerjoin(Client, Client.id == Project.client_id)
         .filter(or_(*conds)))
    if hasattr(Project, "is_deleted"):
        q = q.filter(or_(Project.is_deleted.is_(False), Project.is_deleted.is_(None)))
    found = q.order_by(Project.id).all()
    for pid, code, cname in found:
        print(f"  project {pid:<6} {code or ''}  ({cname or ''})")
    return [pid for pid, _, _ in found]


def _apply(db, f, source, html_path, repaired, username):
    from app.domains.files import version_service
    from app.utils.timezone import now_ist_naive

    user_id = None
    if username:
        from app.domains.auth.models import User
        u = db.query(User).filter(User.username == username).first()
        user_id = u.id if u else None
    version_service.archive_existing_file(
        db, existing_file=f, base_path=os.path.dirname(source),
        uploaded_by_id=user_id, source_path=source, reason="duplicate-text repair",
    )
    tmp = source + ".duprepair.tmp"
    shutil.copy2(repaired, tmp)
    os.replace(tmp, source)
    # the editor reopens the cached HTML only when it is newer than the DOCX
    try:
        m = os.path.getmtime(source)
        os.utime(html_path, (m + 1, m + 1))
    except OSError:
        pass
    f.version = (f.version or 0) + 1
    f.uploaded_at = now_ist_naive()
    db.commit()
    try:  # technical-editor findings refer to old paragraph indexes
        from app.domains.processing.technical_editor_service import RESULTS_DIR
        scan = RESULTS_DIR / f"{f.id}_scan.json"
        if scan.exists():
            scan.unlink()
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sel = ap.add_mutually_exclusive_group()
    sel.add_argument("--all", action="store_true", help="every Word file in the database")
    sel.add_argument("--project-id", type=int, help="Word files of one project")
    sel.add_argument("--file-id", type=int, action="append", help="a file id (repeatable)")
    ap.add_argument("--client", action="append",
                    help="only projects of this client (repeatable): company name part, project client "
                         "name or division code, e.g. --client WKH, --client \"Wolters Kluwer\", --client KLUPA02")
    ap.add_argument("--apply", action="store_true", help="write repairs (default: report only)")
    ap.add_argument("--user", help="username credited for the repaired version (optional)")
    ap.add_argument("--csv", help="write the report to this CSV file")
    ap.add_argument("--keep-dir", help="also copy each repaired DOCX here (for review before --apply)")
    args = ap.parse_args()
    if not (args.all or args.project_id or args.file_id or args.client):
        ap.error("give one of --all, --project-id, --file-id or --client")

    db = SessionLocal()
    rows = []
    try:
        q = db.query(File).filter(File.filename.ilike("%.docx"))
        if args.project_id:
            q = q.filter(File.project_id == args.project_id)
        if args.file_id:
            q = q.filter(File.id.in_(args.file_id))
        if args.client:
            project_ids = _client_project_ids(db, args.client)
            print(f"client {', '.join(args.client)}: {len(project_ids)} projects")
            q = q.filter(File.project_id.in_(project_ids or [-1]))
        files = q.order_by(File.id).all()
        print(f"{len(files)} Word files to check{' (APPLY)' if args.apply else ' (dry run)'}\n")

        for f in files:
            row = {"file_id": f.id, "project_id": getattr(f, "project_id", None), "filename": f.filename,
                   "status": "", "extra_copies": "", "detail": "", "path": ""}
            try:
                source, html_path = _resolve(db, f)
                if not source:
                    row["status"] = "MISSING_DOCX"
                    rows.append(row)
                    continue
                row["path"] = source
                has_html = bool(html_path and os.path.exists(html_path))
                info = duplicate_count(source, html_path if has_html else None)
                extra = info["extra"]
                row["extra_copies"] = sum(n - (h or 1) for n, h in extra.values())

                if has_html and not extra:
                    # clean against the HTML - unless the HTML was itself rebuilt from a damaged DOCX
                    hist, last_clean = _version_history(db, f, source)
                    grown_now = hist[-1][1] if hist else 0
                    if grown_now:
                        row["status"] = "IN_HTML_TOO"
                        row["detail"] = (f"{grown_now} texts repeated more than in the first version; "
                                         + (f"last clean version {last_clean[0]}: {last_clean[1]}" if last_clean
                                            else "no clean archived version found"))
                    else:
                        row["status"] = "CLEAN"
                    rows.append(row)
                    continue
                if not has_html:
                    # Every editor save writes the HTML and archives a version: with neither,
                    # the file was never saved in the editor and cannot carry this damage.
                    hist, last_clean = _version_history(db, f, source)
                    grown_now = hist[-1][1] if hist else None
                    if not hist:
                        row["status"] = "CLEAN"
                        row["detail"] = "never saved in the editor (no editor HTML, no older version)"
                    elif grown_now == 0:
                        row["status"] = "CLEAN"
                        row["detail"] = "no editor HTML; repeats match the first version"
                    elif grown_now is None:
                        row["status"] = "CHECK"
                        row["detail"] = "no editor HTML and the versions could not be compared"
                    else:
                        row["status"] = "NO_HTML"
                        row["detail"] = (f"{grown_now} texts repeated more than in the first version; "
                                         + (f"last clean version {last_clean[0]}: {last_clean[1]}" if last_clean
                                            else "no clean archived version found"))
                    rows.append(row)
                    continue

                with tempfile.TemporaryDirectory() as td:
                    out = os.path.join(td, os.path.basename(source))
                    res = repair_docx_from_html(source, html_path, out)
                    failed = [f"{n}: {d}" for n, ok, d in res.checks if not ok]
                    summary = (f"kept {res.kept}/{res.docx_elements}, dropped {res.dropped_stale} stale copies "
                               f"+ {res.dropped_empty} empty; ids renumbered {res.renumbered_revisions + res.renumbered_bookmarks}")
                    if not res.written or not res.ok:
                        row["status"] = "REFUSED"
                        bits = [res.reason]
                        if res.unmatched_html:
                            bits.append("HTML blocks with no DOCX match: " + " | ".join(res.unmatched_html[:3]))
                        if res.lost:
                            bits.append("text only in a dropped copy: " + " | ".join(res.lost[:3]))
                        if res.lost_comments:
                            bits.append(f"comments only in dropped copies: {res.lost_comments}")
                        bits += failed[:3]
                        row["detail"] = "; ".join(b for b in bits if b)
                        rows.append(row)
                        continue
                    if args.keep_dir:
                        os.makedirs(args.keep_dir, exist_ok=True)
                        shutil.copy2(out, os.path.join(args.keep_dir, f"{f.id}_{os.path.basename(source)}"))
                    if args.apply:
                        _apply(db, f, source, html_path, out, args.user)
                        row["status"] = "REPAIRED"
                    else:
                        row["status"] = "REPAIRABLE"
                    row["detail"] = summary
            except Exception as e:
                db.rollback()
                row["status"] = "ERROR"
                row["detail"] = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            rows.append(row)
    finally:
        db.close()

    order = ["REPAIRED", "REPAIRABLE", "REFUSED", "IN_HTML_TOO", "NO_HTML", "CHECK", "ERROR", "MISSING_DOCX", "CLEAN"]
    rows.sort(key=lambda r: (order.index(r["status"]) if r["status"] in order else 99, r["file_id"]))
    for r in rows:
        if r["status"] == "CLEAN":
            continue
        print(f'[{r["status"]:<11}] file {r["file_id"]:<6} {r["filename"]}  extra copies: {r["extra_copies"]}')
        if r["detail"]:
            print(f'              {r["detail"]}')
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("\nsummary:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)))
    if not args.apply and counts.get("REPAIRABLE"):
        print("dry run: nothing changed. Re-run with --apply to repair the REPAIRABLE files.")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["file_id"])
            wr.writeheader()
            wr.writerows(rows)
        print("report:", args.csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

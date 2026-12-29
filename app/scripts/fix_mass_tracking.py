"""Find and repair Word files in which one save marked (nearly) the whole text as one person's insertion.

Cause: in the Technical / Language review editors, Ctrl+Z undid the editor's own
document load and the editor tracked the restored text as new ("One accidental
Ctrl + Z after 46 pages of corrections, and the entire file is now tracked").
Deploy the fixed editor first (TrackChanges.ts / undoHistory.ts) and the save
check (app/processing/mass_tracking.py).

For each Word file (all, one client, one project, or given file ids) the script:

  1. measures how much of the text each author's insertions cover;
  2. if one author covers at least 60%, finds the newest archived version in which
     that author covered under 50% (the version before the accident);
  3. builds a repaired copy: text inside that author's insertions that the older
     version already had is taken out of the insertion (plain again, or given back
     to its original author's insertion if it was tracked there). Text the older
     version did not have stays tracked - those are the real corrections;
  4. with --apply only: archives the current DOCX as a CMS version (reason
     "mass-tracking repair"), puts the repaired one in its place (version +1) and
     moves the editor's cached HTML aside (<name>.html.masstrack.bak) so the editor
     rebuilds it from the repaired DOCX.

Statuses:
  OK          no author covers 60% of the text
  REPAIRABLE  dry run: a repair was built (see shares before / after)
  REPAIRED    --apply: repaired and archived
  CHECK       mass-tracked, but no older version to compare with, or the repair
              hardly changed anything: look at the file by hand
  ERROR / MISSING_DOCX

Safety: dry run by default; --apply writes. Nothing is deleted: the replaced DOCX
stays in Archive, the editor HTML is renamed, not removed.

Run (inside the backend container, in /app)::

    python -m app.scripts.fix_mass_tracking --client WKH
    python -m app.scripts.fix_mass_tracking --file-id 5358 --keep-dir /tmp/mass_preview
    python -m app.scripts.fix_mass_tracking --client WKH --apply --csv /tmp/mass_tracking.csv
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
from app.processing.mass_tracking import (  # noqa: E402
    BEFORE_MAX,
    SUSPECT_SHARE,
    insert_shares,
    unwrap_existing_insertions,
)
from app.scripts.fix_duplicate_docx import _client_project_ids, _resolve  # noqa: E402


def _reference_version(db, f, author):
    """Newest archived version in which ``author``'s insertions cover under BEFORE_MAX of the text."""
    versions = (db.query(FileVersion).filter(FileVersion.file_id == f.id)
                .order_by(FileVersion.version_num.desc()).all())
    for v in versions:
        if not v.path or not os.path.exists(v.path) or not v.path.lower().endswith(".docx"):
            continue
        try:
            total, shares = insert_shares(v.path)
        except Exception:
            continue
        if total and shares.get(author, 0.0) < BEFORE_MAX:
            return v
    return None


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
        uploaded_by_id=user_id, source_path=source, reason="mass-tracking repair",
    )
    tmp = source + ".masstrack.tmp"
    shutil.copy2(repaired, tmp)
    os.replace(tmp, source)
    # the cached editor HTML holds the same mass tracking: set it aside so the editor rebuilds it
    if html_path and os.path.exists(html_path):
        os.replace(html_path, html_path + ".masstrack.bak")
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
    ap.add_argument("--client", action="append", help="only projects of this client (repeatable), e.g. --client WKH")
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
                   "status": "", "author": "", "share_now": "", "share_after": "", "reference": "",
                   "detail": "", "path": ""}
            try:
                source, html_path = _resolve(db, f)
                if not source:
                    row["status"] = "MISSING_DOCX"
                    rows.append(row)
                    continue
                row["path"] = source
                total, shares = insert_shares(source)
                top = max(shares, key=shares.get) if shares else None
                if not top or shares[top] < SUSPECT_SHARE:
                    row["status"] = "OK"
                    rows.append(row)
                    continue
                row["author"], row["share_now"] = top, f"{shares[top]:.0%}"
                ref = _reference_version(db, f, top)
                if ref is None:
                    row["status"] = "CHECK"
                    row["detail"] = f"{total} chars; no archived version with less than {BEFORE_MAX:.0%} by {top}"
                    rows.append(row)
                    continue
                row["reference"] = f"v{ref.version_num}: {ref.path}"
                with tempfile.TemporaryDirectory() as td:
                    out = os.path.join(td, os.path.basename(source))
                    res = unwrap_existing_insertions(source, ref.path, out, author=top)
                    row["share_after"] = f"{res.share_after:.0%}"
                    row["detail"] = (f"untracked {res.chars_untracked} chars, given back to their author "
                                     f"{res.chars_reattributed}, still tracked {res.chars_still_tracked}; "
                                     f"{res.paragraphs_matched} paragraphs matched, "
                                     f"{res.paragraph_marks_untracked} paragraph marks untracked")
                    if not res.written or res.share_after >= SUSPECT_SHARE:
                        row["status"] = "CHECK"
                        row["detail"] += "; the repair left most of the text tracked: compare by hand"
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
            except Exception as e:
                db.rollback()
                row["status"] = "ERROR"
                row["detail"] = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            rows.append(row)
    finally:
        db.close()

    order = ["REPAIRED", "REPAIRABLE", "CHECK", "ERROR", "MISSING_DOCX", "OK"]
    rows.sort(key=lambda r: (order.index(r["status"]) if r["status"] in order else 99, r["file_id"]))
    for r in rows:
        if r["status"] == "OK":
            continue
        print(f'[{r["status"]:<10}] file {r["file_id"]:<6} {r["filename"]}  {r["author"]}: '
              f'{r["share_now"]}{" -> " + r["share_after"] if r["share_after"] else ""}')
        for k in ("reference", "detail"):
            if r[k]:
                print(f"             {r[k]}")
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

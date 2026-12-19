"""Chapters stuck after Edit stages: the current stage is finished, a stage was added after it, but the
chapter never moved on (e.g. the added stage was still in the project's Step A "skipped stages").

For each chapter of the project (not completed) whose current stage is finished and nothing later started:
  - stages added with Edit stages are removed from file_details.skipped_stages[track]
  - the chapter moves into its next stage now (owner from Stage Management, "arrived" event, In-progress)

Dry run by default; --apply saves.

  docker exec cms_backend python -m app.domains.workflow.repair_stuck Blakey_190874
  docker exec cms_backend python -m app.domains.workflow.repair_stuck Blakey_190874 --apply
"""
import sys

from sqlalchemy.orm.attributes import flag_modified

from app import models  # noqa: F401  (every mapper, e.g. Project.files)
from app.database import SessionLocal
from app.domains.projects.models import Project
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo
from app.domains.workflow.stage_edits import _done, _rows, _started, chain, start_stage


def main(code: str, apply: bool) -> None:
    db = SessionLocal()
    try:
        p = db.query(Project).filter(Project.project_code == code).first()
        if not p:
            print(f"No project {code}")
            return
        fd = dict(p.file_details or {}) if isinstance(p.file_details, dict) else {}
        added = {h.get("stage") for h in fd.get("stage_edits_history") or [] if h.get("action") == "add"}
        sk = {k: list(v or []) for k, v in (fd.get("skipped_stages") or {}).items()} \
            if isinstance(fd.get("skipped_stages"), dict) else {}
        print("skipped_stages:", sk)
        print("stages added with Edit stages:", sorted(x for x in added if x))
        changed_sk = False
        for trk, lst in sk.items():
            keep = [x for x in lst if x not in added]
            if keep != lst:
                print(f"  un-skip in {trk}: {sorted(set(lst) - set(keep))}")
                sk[trk] = keep
                changed_sk = True
        if changed_sk and apply:
            fd["skipped_stages"] = sk
            p.file_details = fd
            flag_modified(p, "file_details")
            db.flush()

        now = stage_service.utc_now()
        for ci in db.query(ChapterInfo).filter(ChapterInfo.project == code).all():
            if (ci.status or "").strip().lower() in ("complete", "completed"):
                continue
            names = chain(db, ci.workflow)
            rows = _rows(db, code, ci.chapters)
            cur = ci.stage_name or ""
            if cur not in names or not _done(rows.get(cur)) or (rows[cur].custody_status or "") != "transitioned":
                continue    # (a stage waiting in Ready to move is left for the PM)
            later = names[names.index(cur) + 1:]
            if any(_started(rows.get(n)) for n in later):
                continue
            skipped = set(sk.get(stage_service.chapter_track(ci.chapters)) or [])
            nxt = next((n for n in later if n not in skipped), None)
            sd = rows.get(nxt) if nxt else None
            print(f"{ci.chapters}: at {cur} (finished) → next {nxt or '—'}{'' if sd or not nxt else ' (no stage row!)'}")
            if not apply or sd is None:
                continue
            start_stage(db, code, ci, sd, from_stage=cur, actor="repair", at=now,
                        extra={"repair": "stuck after Edit stages"})
            print(f"  moved to {nxt}" + (f", owner {sd.assignee_name}" if sd.assignee_name else ", no owner found"))
        if apply:
            db.commit()
            print("Saved.")
        else:
            print("Dry run — add --apply to save.")
    finally:
        db.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1], "--apply" in sys.argv[2:])

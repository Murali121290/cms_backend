"""Technical Review decisions (Accept / Ignore) kept on the server, per file.

Decisions used to live only in the browser (localStorage) and were keyed by the finding's
position, so after a save, a re-scan or a reload the positions moved, the keys no longer
matched, and completed or ignored points came back. They also did not follow the user to
another machine.

A decision is keyed by a STABLE fingerprint: the rule, the matched text and a hash of the
text around it (whitespace-normalised, without the match itself), so it survives edits
elsewhere in the chapter and re-scans of the file:

    {"<fingerprint>": {"action": "ignored" | "applied", "rule_id", "surface", "change_id",
                       "user", "at"}}

* "ignored": the finding is hidden on every later scan, until the decision is removed.
* "applied": the fix was applied in the editor. A saved fix no longer matches (the text is
  in house style now); an unsaved one is reported back as applied, so the page keeps it
  done. Undo / Revert removes the decision and the finding is offered again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.core.paths import UPLOADS_DIR

_LOCK = threading.Lock()
_CONTEXT_WINDOW = 40
ACTIONS = ("ignored", "applied")


def _store_path(file_id: int) -> Path:
    folder = Path(UPLOADS_DIR) / "_te_decisions"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{int(file_id)}.json"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def fingerprint(finding: dict) -> str:
    """Stable id of a finding: rule + matched text + the text around it."""
    surface = finding.get("surface") or ""
    context = finding.get("context") or ""
    if "⟪" in context and "⟫" in context:
        before, rest = context.split("⟪", 1)
        after = rest.split("⟫", 1)[1] if "⟫" in rest else ""
    else:
        before, after = context, ""
    before = before.replace("…", "")[-_CONTEXT_WINDOW:]
    after = after.replace("…", "")[:_CONTEXT_WINDOW]
    key = "|".join((finding.get("rule_id") or "", _norm(surface), _norm(before), _norm(after)))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]


def load(file_id: int) -> dict:
    path = _store_path(file_id)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(file_id: int, data: dict) -> None:
    path = _store_path(file_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def record(file_id: int, items: list[dict], user: str = "") -> dict:
    """Upsert decisions: items = [{fingerprint, action, rule_id?, surface?, change_id?}]."""
    now = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        data = load(file_id)
        for it in items:
            fp = it.get("fingerprint")
            action = it.get("action")
            if not fp or action not in ACTIONS:
                continue
            data[fp] = {
                "action": action,
                "rule_id": it.get("rule_id") or "",
                "surface": it.get("surface") or "",
                "change_id": it.get("change_id"),
                "user": user,
                "at": now,
            }
        _save(file_id, data)
        return data


def remove(file_id: int, fingerprints: list[str] | None = None) -> dict:
    """Remove some decisions (undo / revert), or all of them when ``fingerprints`` is None."""
    with _LOCK:
        if fingerprints is None:
            data: dict = {}
        else:
            data = load(file_id)
            for fp in fingerprints:
                data.pop(fp, None)
        _save(file_id, data)
        return data


def annotate(file_id: int, findings: list[dict]) -> tuple[list[dict], int]:
    """Add ``fingerprint`` and ``decision`` to each finding; drop ignored ones.

    Returns (findings, number hidden because ignored).
    """
    decisions = load(file_id)
    out: list[dict] = []
    hidden = 0
    for f in findings:
        fp = fingerprint(f)
        f["fingerprint"] = fp
        d = decisions.get(fp)
        if d and d.get("action") == "ignored":
            hidden += 1
            continue
        f["decision"] = d.get("action") if d else None
        if d and d.get("change_id"):
            f["decision_change_id"] = d["change_id"]
        out.append(f)
    return out, hidden

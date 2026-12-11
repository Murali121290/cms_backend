"""Review stages and the author name stamped on their tracked changes and comments.

Every review page (and the batch process behind it) writes Word tracked changes
(w:ins / w:del) and new comments under ONE stage name, so the Reviewing Pane in Word
shows which stage made a change:

    Structuring (tagging, cross-references, AI structuring)  -> S4c_tagging
    Reference Validation (page, validator, converter, AQs)   -> S4c_Reference
    Technical Review (page, TE engine fixes)                 -> S4c_TE
    Language Review (page, LangQA batch)                     -> S4c_LE

The person who made the change is recorded in the CMS (comments.created_by_name,
review_change_audit), never in the Word author field. The author's own comments and
changes keep their original name and date.

A project can rename the stages with ``project.settings["stage_authors"]``
(e.g. {"te": "S4Carlisle_TE"}).
"""
from __future__ import annotations

from typing import Any

STAGE_AUTHOR: dict[str, str] = {
    "tagging": "S4c_tagging",
    "reference": "S4c_Reference",
    "te": "S4c_TE",
    "le": "S4c_LE",
}

# Accepted spellings for the stage key (page names, older process names)
_ALIASES = {
    "structuring": "tagging", "structure": "tagging", "tag": "tagging", "tagging": "tagging",
    "ref": "reference", "reference": "reference", "references": "reference", "reference_validation": "reference",
    "te": "te", "technical": "te", "technical_review": "te", "technical_edit": "te",
    "le": "le", "language": "le", "language_review": "le", "language_edit": "le", "langqa": "le",
}

STAGE_LABEL = {"tagging": "Structuring", "reference": "Reference Validation", "te": "Technical Review",
               "le": "Language Review"}


def normalize_stage(stage: str | None) -> str | None:
    """'Technical' / 'te' / 'technical_review' -> 'te'; None when unknown or empty."""
    if not stage:
        return None
    return _ALIASES.get(str(stage).strip().lower().replace("-", "_").replace(" ", "_"))


def _project_overrides(project: Any) -> dict:
    settings = getattr(project, "settings", None) if project is not None else None
    if isinstance(settings, dict):
        over = settings.get("stage_authors")
        if isinstance(over, dict):
            return over
    return {}


def stage_author(stage: str | None, project: Any = None, default: str | None = None) -> str | None:
    """Word author name for a stage ('te' -> 'S4c_TE'). ``default`` when the stage is unknown."""
    key = normalize_stage(stage)
    if key is None:
        return default
    over = _project_overrides(project)
    return str(over.get(key) or STAGE_AUTHOR[key])


def human_author(user: Any, default: str = "S4c_User") -> str:
    """Word author name for human/manual edits: 'S4c_<first_name>' (fallback: username)."""
    if user is None:
        return default
    raw = (getattr(user, "first_name", None) or "").strip()
    if not raw:
        raw = (getattr(user, "username", None) or "").strip()
    if not raw:
        return default
    clean = "_".join(raw.split())
    if clean.lower().startswith("s4c_"):
        return clean
    return f"S4c_{clean}"


def stage_of_author(author: str | None) -> str | None:
    """'S4c_TE' -> 'te' (None for the manuscript author or anyone else)."""
    if not author:
        return None
    for key, name in STAGE_AUTHOR.items():
        if author.strip().lower() == name.lower():
            return key
    return None


def initials_for(author: str | None) -> str:
    """Word comment initials: 'S4c_TE' -> 'TE', 'Dr. Jane Smith' -> 'DJS'."""
    a = (author or "").strip()
    if not a:
        return "AQ"
    if stage_of_author(a):
        return a.split("_", 1)[-1][:4].upper()
    return "".join(w[0] for w in a.replace("_", " ").split() if w)[:4].upper() or "AQ"

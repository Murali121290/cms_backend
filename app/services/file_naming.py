"""File & job-folder naming service for Manuscript Analysis first."""
from __future__ import annotations

import json
import os
import re
from io import BytesIO
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from app.domains.clients.models import Client, FileNamingFormat
from app.domains.workflow import access
from app.services import file_service

ALLOWED_TOKENS: set[str] = {
    "isbn",
    "isbn:last5",
    "author_last",
    "author_last:first3",
    "author_last:nospace",
    "nn",
    "nn:3",
    "letter",
    "job_no",
    "job_id",
    "job_id:prefix",
    "client_id",
    "article_author",
    "article_type",
    "doi:last8",
    "fig",
    "base",
}

_TOKEN_RE = re.compile(r"\{([^{}]+)\}")
_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_SUFFIX_NOISE_RE = re.compile(r"(?:[_\-\s]*(?:v\d+|updated|ma|corrected))+$", re.IGNORECASE)

# Seeded catalog: General fallback + 19 client formats from Client-wise Details.xlsx
DEFAULT_FILE_NAMING_FORMATS: list[dict[str, Any]] = [
    {
        "name": "General",
        "is_general": True,
        "kind": "book",
        "notes": "13-digit ISBN_CH01: 9781284338119_CH01, _PT01, _FMxx, _BMxx. Job folder: Author surname_6-digit job no",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{isbn}_CH{nn}",
            "part": "{isbn}_PT{nn}",
            "parts": {
                "FM": "{isbn}_FM",
                "BM": "{isbn}_BM",
                "Index": "{isbn}_Index",
                "Reference": "{isbn}_Reference",
                "Appendix": "{isbn}_App{letter}",
                "TOC": "{isbn}_TOC",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "JBL",
        "is_general": False,
        "kind": "book",
        "notes": "Same as General: 13-digit ISBN_CH01, _PT01, _FMxx, _BMxx.",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{isbn}_CH{nn}",
            "part": "{isbn}_PT{nn}",
            "parts": {
                "FM": "{isbn}_FM",
                "BM": "{isbn}_BM",
                "Index": "{isbn}_Index",
                "Reference": "{isbn}_Reference",
                "Appendix": "{isbn}_App{letter}",
                "TOC": "{isbn}_TOC",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "BEP",
        "is_general": False,
        "kind": "book",
        "notes": "Author first 3 + last 5 of ISBN: War00000_Complete Book, _BCC, _Keyword",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last:first3}{isbn:last5}_Ch{nn}",
            "part": "",
            "parts": {
                "FM": "{author_last:first3}{isbn:last5}_FM",
                "BM": "{author_last:first3}{isbn:last5}_BM",
                "Index": "{author_last:first3}{isbn:last5}_Index",
                "Reference": "{author_last:first3}{isbn:last5}_Reference",
                "Complete Book": "{author_last:first3}{isbn:last5}_Complete Book",
                "BCC": "{author_last:first3}{isbn:last5}_BCC",
                "Keyword": "{author_last:first3}{isbn:last5}_Keyword",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Pelagic/Crowood",
        "is_general": False,
        "kind": "book",
        "notes": "Complete Book",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "Complete Book_Ch{nn}",
            "part": "",
            "parts": {
                "FM": "FM",
                "BM": "BM",
                "Index": "Index",
                "Reference": "Reference",
                "Complete Book": "Complete Book",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "LWW",
        "is_general": False,
        "kind": "book",
        "notes": "Author + ISBN13 + -ch001: Hashemi9781284338119-ch001, -fm, -bm, -reference",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last}{isbn}-ch{nn:3}",
            "part": "{author_last}{isbn}-pt{nn}",
            "parts": {
                "FM": "{author_last}{isbn}-fm",
                "BM": "{author_last}{isbn}-bm",
                "Index": "{author_last}{isbn}-index",
                "Reference": "{author_last}{isbn}-reference",
                "Appendix": "{author_last}{isbn}-app{letter}",
                "TOC": "{author_last}{isbn}-toc",
            },
            "art": "{base}-f{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "KH",
        "is_general": False,
        "kind": "book",
        "notes": "Author first 3 + last 5 of ISBN: Law12345_Ch01, _FM, _Spread sheet, _BM",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last:first3}{isbn:last5}_Ch{nn}",
            "part": "",
            "parts": {
                "FM": "{author_last:first3}{isbn:last5}_FM",
                "BM": "{author_last:first3}{isbn:last5}_BM",
                "Index": "{author_last:first3}{isbn:last5}_Index",
                "Reference": "{author_last:first3}{isbn:last5}_Reference",
                "Spread sheet": "{author_last:first3}{isbn:last5}_Spread sheet",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "GW/Waveland",
        "is_general": False,
        "kind": "book",
        "notes": "Ch01…Ch12, FM, Index, AppA",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "Ch{nn}",
            "part": "",
            "parts": {
                "FM": "FM",
                "BM": "BM",
                "Index": "Index",
                "Reference": "Reference",
                "Appendix": "App{letter}",
                "TOC": "TOC",
            },
            "art": "{base}_Fig{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "HSP",
        "is_general": False,
        "kind": "journal",
        "notes": "Job-ID prefix_article first author_DOI last 8: AMA_Began_PICD9625",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{job_id:prefix}_{job_no}",
            "chapter": "{job_id:prefix}_{article_author}_{doi:last8}_{nn}",
            "part": "",
            "parts": {
                "FM": "{job_id:prefix}_FM",
                "BM": "{job_id:prefix}_BM",
                "Index": "{job_id:prefix}_Index",
                "Reference": "{job_id:prefix}_Reference",
                "TOC": "{job_id:prefix}_TOC",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Springer",
        "is_general": False,
        "kind": "book",
        "notes": "Author + last 5 of ISBN: Murphy12345_Ch01, _FM, _Reference, _BM",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last}{isbn:last5}_Ch{nn}",
            "part": "",
            "parts": {
                "FM": "{author_last}{isbn:last5}_FM",
                "BM": "{author_last}{isbn:last5}_BM",
                "Index": "{author_last}{isbn:last5}_Index",
                "Reference": "{author_last}{isbn:last5}_Reference",
                "Appendix": "{author_last}{isbn:last5}_App{letter}",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "PSUP",
        "is_general": False,
        "kind": "journal",
        "notes": "00_TOC, 01_James, 08_Book Review",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{job_id}_{job_no}",
            "chapter": "{nn}_{article_author}",
            "part": "",
            "parts": {
                "FM": "00_FM",
                "BM": "99_BM",
                "Index": "Index",
                "Reference": "Reference",
                "TOC": "00_TOC",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Asbury",
        "is_general": False,
        "kind": "journal",
        "notes": "00_TOC, 01_James, 08_Book Review",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{job_id}_{job_no}",
            "chapter": "{nn}_{article_author}",
            "part": "",
            "parts": {
                "FM": "00_FM",
                "BM": "99_BM",
                "Index": "Index",
                "Reference": "Reference",
                "TOC": "00_TOC",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Mattioli",
        "is_general": False,
        "kind": "journal",
        "notes": "Article type_4-digit client no: DPC_7782",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{client_id}_{job_no}",
            "chapter": "{article_type}_{client_id}_{nn}",
            "part": "",
            "parts": {
                "FM": "FM_{client_id}",
                "BM": "BM_{client_id}",
                "Index": "Index_{client_id}",
                "Reference": "Reference_{client_id}",
                "TOC": "TOC_{client_id}",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "HK",
        "is_general": False,
        "kind": "book",
        "notes": "Client ID_chap01: P6347_chap01, _fm, _index, _reference",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{client_id}_{job_no}",
            "chapter": "{client_id}_chap{nn}",
            "part": "",
            "parts": {
                "FM": "{client_id}_fm",
                "BM": "{client_id}_bm",
                "Index": "{client_id}_index",
                "Reference": "{client_id}_reference",
            },
            "art": "{base}_f{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Putman",
        "is_general": False,
        "kind": "book",
        "notes": "Author_Ch01: Krayank_Ch01, _FM, _Reference",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last}_Ch{nn}",
            "part": "",
            "parts": {
                "FM": "{author_last}_FM",
                "BM": "{author_last}_BM",
                "Index": "{author_last}_Index",
                "Reference": "{author_last}_Reference",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Artech House",
        "is_general": False,
        "kind": "book",
        "notes": "Author (no space) + no.: Krayank01, KrayankFM, KrayankReference, KrayankATA",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "{author_last:nospace}{nn}",
            "part": "",
            "parts": {
                "FM": "{author_last:nospace}FM",
                "BM": "{author_last:nospace}BM",
                "Index": "{author_last:nospace}Index",
                "Reference": "{author_last:nospace}Reference",
                "ATA": "{author_last:nospace}ATA",
            },
            "art": "{base}_F{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Archtype",
        "is_general": False,
        "kind": "book",
        "notes": "Chapter 01, FM, Index, Reference / Appendix / Glossary",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "Chapter {nn}",
            "part": "",
            "parts": {
                "FM": "FM",
                "BM": "BM",
                "Index": "Index",
                "Reference": "Reference",
                "Appendix": "Appendix {letter}",
                "Glossary": "Glossary",
            },
            "art": "{base}_Fig{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Aspen",
        "is_general": False,
        "kind": "book",
        "notes": "Chapter 01, FM, Index, Reference / Appendix / Glossary",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "Chapter {nn}",
            "part": "",
            "parts": {
                "FM": "FM",
                "BM": "BM",
                "Index": "Index",
                "Reference": "Reference",
                "Appendix": "Appendix {letter}",
                "Glossary": "Glossary",
            },
            "art": "{base}_Fig{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "CGRN",
        "is_general": False,
        "kind": "book",
        "notes": "Chapter 01, FM, Index, Reference / Appendix / Glossary",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "Chapter {nn}",
            "part": "",
            "parts": {
                "FM": "FM",
                "BM": "BM",
                "Index": "Index",
                "Reference": "Reference",
                "Appendix": "Appendix {letter}",
                "Glossary": "Glossary",
            },
            "art": "{base}_Fig{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Emond",
        "is_general": False,
        "kind": "book",
        "notes": 'Job ID without "e" + nn: dclp7-00fm, dclp7-01, dclp7-08-index',
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{job_id:prefix}_{job_no}",
            "chapter": "{job_id:prefix}-{nn}",
            "part": "",
            "parts": {
                "FM": "{job_id:prefix}-00fm",
                "BM": "{job_id:prefix}-bm",
                "Index": "{job_id:prefix}-08-index",
                "Reference": "{job_id:prefix}-ref",
            },
            "art": "{base}-f{fig}",
            "manual": False,
            "case": "keep",
        },
    },
    {
        "name": "Class UK",
        "is_general": False,
        "kind": "book",
        "notes": "Given by the client (manual): 01_ED_Pilbery",
        "source": "Client-wise Details.xlsx",
        "rule": {
            "job_folder": "{author_last}_{job_no}",
            "chapter": "",
            "part": "",
            "parts": {},
            "art": "",
            "manual": True,
            "case": "keep",
        },
    },
]


def seed_default_file_naming_formats(db: Session) -> list[FileNamingFormat]:
    """Ensure the General row and all 19 default formats exist (idempotent)."""
    existing = {f.name: f for f in db.query(FileNamingFormat).all()}
    created: list[FileNamingFormat] = []
    for item in DEFAULT_FILE_NAMING_FORMATS:
        if item["name"] in existing:
            continue
        rec = FileNamingFormat(
            name=item["name"],
            client_codes=[],
            is_general=item["is_general"],
            kind=item["kind"],
            rule=dict(item["rule"]),
            notes=item.get("notes"),
            source=item.get("source", "Client-wise Details.xlsx"),
            active=True,
        )
        db.add(rec)
        created.append(rec)
    if created:
        db.commit()
        for r in created:
            db.refresh(r)
    return created


def get_format_for_client_code(db: Session, client_code: Optional[str]) -> Optional[FileNamingFormat]:
    formats = db.query(FileNamingFormat).filter(FileNamingFormat.active == True).all()  # noqa: E712
    key = access.client_code_key(client_code)
    if key:
        for fmt in formats:
            if fmt.is_general:
                continue
            codes = fmt.client_codes or []
            if any(access.client_code_key(c) == key for c in codes):
                return fmt
    for fmt in formats:
        if fmt.is_general:
            return fmt
    return None


def get_format_for_project(db: Session, project) -> Optional[FileNamingFormat]:
    code = getattr(project, "division_code", None)
    if not code and getattr(project, "client_id", None):
        client = db.query(Client).filter(Client.id == project.client_id).first()
        if client:
            code = client.division
    return get_format_for_client_code(db, code)


def find_unknown_tokens(template: Optional[str]) -> list[str]:
    if not template:
        return []
    bad: list[str] = []
    for m in _TOKEN_RE.finditer(template):
        token = m.group(1).strip()
        if token not in ALLOWED_TOKENS and f"{{{token}}}" not in bad:
            bad.append(f"{{{token}}}")
    return bad


def validate_rule(rule: Optional[dict[str, Any]]) -> list[str]:
    """Return a list of validation errors for a naming rule dict."""
    if not isinstance(rule, dict):
        return ["Rule must be an object."]
    errors: list[str] = []
    manual = bool(rule.get("manual"))
    chapter_tpl = (rule.get("chapter") or "").strip()
    if not manual:
        if not chapter_tpl or ("{nn}" not in chapter_tpl and "{nn:3}" not in chapter_tpl):
            errors.append("Chapter template must include {nn} or {nn:3} unless manual mode is enabled.")

    case_val = (rule.get("case") or "keep").strip().lower()
    if case_val not in {"keep", "upper", "lower"}:
        errors.append(f"Invalid case value: {case_val!r} (expected keep, upper, or lower).")

    fields: list[tuple[str, Optional[str]]] = [
        ("job_folder", rule.get("job_folder")),
        ("chapter", rule.get("chapter")),
        ("part", rule.get("part")),
        ("art", rule.get("art")),
    ]
    parts = rule.get("parts") or {}
    if isinstance(parts, dict):
        for k, v in parts.items():
            fields.append((f"parts.{k}", v))
    for field_name, tpl in fields:
        unknown = find_unknown_tokens(tpl)
        if unknown:
            errors.append(f"Unknown token(s) in {field_name}: {', '.join(unknown)}")
    return errors


def _extract_author_last(raw_author: Optional[str]) -> str:
    txt = (raw_author or "").strip()
    if not txt:
        return ""
    first_part = txt.split(",")[0].strip()
    words = [w for w in first_part.split() if w]
    return words[-1] if words else ""


def _extract_job_no(project_obj: Any, row: dict[str, Any]) -> str:
    if row.get("job_no"):
        return str(row["job_no"]).strip()
    fd = _get_fd(project_obj)
    if fd.get("job_no"):
        return str(fd["job_no"]).strip()
    code = str(_get_attr(project_obj, "project_code") or _get_attr(project_obj, "code") or "").strip()
    m = re.search(r"(\d{4,})$", code)
    if m:
        return m.group(1)
    return code


def _get_fd(project_obj: Any) -> dict[str, Any]:
    if isinstance(project_obj, dict):
        fd = project_obj.get("file_details") or {}
        return fd if isinstance(fd, dict) else {}
    fd = getattr(project_obj, "file_details", None) or {}
    return fd if isinstance(fd, dict) else {}


def _get_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _job_id_prefix(val: str) -> str:
    v = (val or "").strip()
    if not v:
        return ""
    if re.search(r"\de$", v, re.IGNORECASE):
        return v[:-1]
    if "-" in v or "_" in v:
        return re.split(r"[-_]", v, maxsplit=1)[0]
    m = re.match(r"^([A-Za-z]+)\d+$", v)
    if m:
        return m.group(1)
    return v


def _project_token_values(project: Any, row: dict[str, Any]) -> dict[str, str]:
    fd = _get_fd(project)
    raw_isbn = str(row.get("isbn") or _get_attr(project, "isbn_no") or fd.get("isbn") or "").strip()
    clean_isbn = re.sub(r"[^0-9Xx]", "", raw_isbn) or raw_isbn
    raw_author = str(
        row.get("author_last")
        or row.get("author")
        or _get_attr(project, "author")
        or _get_attr(project, "author_name")
        or fd.get("author")
        or fd.get("author_name")
        or ""
    ).strip()
    author_last = row.get("author_last") or _extract_author_last(raw_author) or raw_author
    job_no = _extract_job_no(project, row)
    job_id = str(row.get("job_id") or fd.get("job_id") or _get_attr(project, "job_id") or job_no).strip()
    client_id = str(
        row.get("client_id")
        or fd.get("client_id")
        or fd.get("client_book_id")
        or _get_attr(project, "client_project_id")
        or ""
    ).strip()

    nn_raw = str(row.get("nn") or "").strip()
    nn_digits = re.sub(r"\D", "", nn_raw)
    nn2 = nn_digits.zfill(2) if nn_digits else nn_raw
    nn3 = nn_digits.zfill(3) if nn_digits else nn_raw

    doi_val = str(row.get("doi") or fd.get("doi") or "").strip()

    return {
        "isbn": clean_isbn,
        "isbn:last5": clean_isbn[-5:] if clean_isbn else "",
        "author_last": author_last,
        "author_last:first3": author_last[:3],
        "author_last:nospace": re.sub(r"\s+", "", author_last),
        "nn": nn2,
        "nn:3": nn3,
        "letter": str(row.get("letter") or "A").strip(),
        "job_no": job_no,
        "job_id": job_id,
        "job_id:prefix": _job_id_prefix(job_id),
        "client_id": client_id,
        "article_author": str(row.get("article_author") or "").strip(),
        "article_type": str(row.get("article_type") or "").strip(),
        "doi:last8": doi_val[-8:] if doi_val else "",
        "fig": str(row.get("fig") or "").strip(),
    }


def _apply_case(text: str, case_mode: str) -> str:
    mode = (case_mode or "keep").strip().lower()
    if mode == "upper":
        return text.upper()
    if mode == "lower":
        return text.lower()
    return text


def _render_template(tpl: Optional[str], vals: dict[str, str], base_val: str = "") -> str:
    if not tpl:
        return ""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key == "base":
            return base_val
        if key in vals:
            return vals[key]
        return match.group(0)

    return _TOKEN_RE.sub(repl, tpl)


def render_job_folder(rule: Optional[dict[str, Any]], project: Any, row: Optional[dict[str, Any]] = None) -> str:
    if not rule:
        code = str(_get_attr(project, "project_code") or _get_attr(project, "code") or "Inputs").strip()
        return code
    vals = _project_token_values(project, row or {})
    tpl = (rule.get("job_folder") or "{author_last}_{job_no}").strip()
    rendered = _render_template(tpl, vals)
    rendered = _apply_case(rendered, rule.get("case", "keep"))
    rendered = re.sub(r"^[_\-\s]+|[_\-\s]+$", "", rendered)
    return rendered or str(_get_attr(project, "project_code") or _get_attr(project, "code") or "Inputs").strip()


# Label used when a format has no pattern of its own for a part.
_PART_FALLBACK_LABEL = {
    "PT": "PT{nn}",
    "Appendix": "App{letter}",
    "TOC": "TOC",
    "Complete Book": "Complete Book",
    "Spread sheet": "Spread sheet",
    "Index": "Index",
    "Reference": "Reference",
    "FM": "FM",
    "BM": "BM",
}


def _fallback_part_template(rule: dict[str, Any], part: str) -> str:
    """Build a pattern for a part the format doesn't define, from the format's own BM/FM pattern.

    e.g. BEP ``{author_last:first3}{isbn:last5}_BM`` gives ``…_TOC`` / ``…_AppA``; LWW ``…-bm`` gives ``…-toc``.
    """
    parts = rule.get("parts") or {}
    label = _PART_FALLBACK_LABEL.get(part) or part
    for key in ("BM", "FM", "Index", "Reference", *parts.keys()):
        tpl = str(parts.get(key) or "")
        if not tpl:
            continue
        # Swap the key's text outside {tokens}, keeping its case style (BM / bm).
        pieces = re.split(r"(\{[^}]*\})", tpl)
        for i in range(len(pieces) - 1, -1, -1):
            piece = pieces[i]
            if piece.startswith("{"):
                continue
            for variant, repl in ((key, label), (key.lower(), label.lower()), (key.upper(), label.upper())):
                pos = piece.rfind(variant)
                if pos >= 0:
                    # keep {tokens} inside the label (e.g. {nn}) as tokens, not lower/upper-cased text
                    repl = re.sub(r"\{[^}]*\}", lambda m: m.group(0).lower(), repl)
                    pieces[i] = piece[:pos] + repl + piece[pos + len(variant):]
                    return "".join(pieces)
    return ""


def _base_stem(rule: dict[str, Any], project: Any, row: dict[str, Any]) -> str:
    vals = _project_token_values(project, row)
    part = str(row.get("part") or "").strip()
    parts = rule.get("parts") or {}
    if part.upper() == "PT":
        tpl = rule.get("part") or parts.get("PT") or _fallback_part_template(rule, "PT") or rule.get("chapter") or ""
    elif part.upper() == "CH" or not part:
        tpl = rule.get("chapter") or ""
    else:
        tpl = parts.get(part) or ""
        if not tpl:
            # case-insensitive fallback in parts dict
            for pk, pv in parts.items():
                if pk.lower() == part.lower():
                    tpl = pv
                    break
        if not tpl:
            tpl = _fallback_part_template(rule, part)
    stem = _render_template(tpl, vals)
    return _apply_case(stem, rule.get("case", "keep"))


_SAMPLE_WORD_RE = re.compile(r"(?:^|[^a-z])sample(?:[^a-z]|$)")


def sample_chapter_label(row: dict[str, Any]) -> str:
    """Chapter name of a Sample row: CH nn -> "Ch NN - Sample", FM / BM -> "FM - Sample" / "BM - Sample",
    Book / Complete Book -> "Book - Sample". Raises ValueError for anything else."""
    from app.domains.workflow import stage_service

    part = str(row.get("part") or "CH").strip()
    nn = str(row.get("nn") or "").strip()
    if part.upper() == "CH":
        if not nn.isdigit() or int(nn) <= 0:
            raise ValueError("Sample: give the chapter number (CH nn), or choose FM, BM or Book.")
        return stage_service.sample_label(nn)
    if part.upper() in {"FM", "BM"}:
        return stage_service.sample_label(part.upper())
    if part.lower() in {"book", "complete book"}:
        return stage_service.sample_label("Book")
    raise ValueError(f"Sample: {part} can't be a sample — choose CH nn, FM, BM or Book.")


def suggest_name(
    rule: Optional[dict[str, Any]],
    project: Any,
    row: dict[str, Any],
    *,
    chapter_base_override: Optional[str] = None,
) -> str:
    """Suggest the target filename for an input row (preserving original extension)."""
    orig_name = str(row.get("filename") or row.get("original_filename") or "").strip()
    ext = os.path.splitext(orig_name)[1]
    row_type = str(row.get("type") or "Manuscript").strip()
    if row_type == "Sample":
        # A sample is named after the sample chapter ("Ch 03 - Sample.docx"), whatever the client's format.
        try:
            return f"{sample_chapter_label(row)}{ext}"
        except ValueError:
            return ""
    if row_type in {"Design", "Cover", "Other"}:
        return os.path.basename(orig_name)
    if not rule:
        return os.path.basename(orig_name)
    if rule.get("manual"):
        return ""

    if row_type == "Art":
        art_tpl = (rule.get("art") or "{base}_F{fig}").strip()
        if "{fig}" in art_tpl and not str(row.get("fig") or "").strip():
            # No figure number (cover, author photo, ...): keep the client's name, the file only moves to Art.
            return os.path.basename(orig_name)
        base_val = chapter_base_override
        if base_val is None:
            ms_row = dict(row)
            if not ms_row.get("part"):
                ms_row["part"] = "CH"
            base_val = _base_stem(rule, project, ms_row)
        vals = _project_token_values(project, row)
        stem = _render_template(art_tpl, vals, base_val=base_val)
        stem = _apply_case(stem, rule.get("case", "keep"))
    else:
        stem = _base_stem(rule, project, row)

    if not stem:
        return ""
    return f"{stem}{ext}"


def preview_examples(rule: dict[str, Any], sample: dict[str, Any]) -> dict[str, str]:
    """Produce live preview filenames using the exact same suggest_name logic."""
    proj = {
        "project_code": sample.get("job_no") or "124590",
        "isbn_no": sample.get("isbn") or "9781284338119",
        "file_details": {
            "author": sample.get("author") or "Hashemi",
            "job_no": sample.get("job_no") or "124590",
            "job_id": sample.get("job_id") or "dclp7e",
            "client_id": sample.get("client_id") or "P6347",
            "doi": sample.get("doi") or "10.1000/PICD9625",
        },
    }
    common = {
        "article_author": sample.get("article_author") or "Began",
        "article_type": sample.get("article_type") or "DPC",
        "doi": sample.get("doi") or "10.1000/PICD9625",
    }
    ch01 = suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "CH", "nn": "01", "filename": "ch01.docx"})
    ch01_base = os.path.splitext(ch01)[0] if ch01 else ""
    return {
        "job_folder": render_job_folder(rule, proj, common),
        "ch01": ch01,
        "ch12": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "CH", "nn": "12", "filename": "ch12.docx"}),
        "FM": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "FM", "filename": "fm.docx"}),
        "BM": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "BM", "filename": "bm.docx"}),
        "Index": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "Index", "filename": "index.docx"}),
        "Reference": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "Reference", "filename": "ref.docx"}),
        "Appendix A": suggest_name(rule, proj, {**common, "type": "Manuscript", "part": "Appendix", "letter": "A", "filename": "appa.docx"}),
        "Art fig 1.1": suggest_name(
            rule, proj, {**common, "type": "Art", "part": "CH", "nn": "01", "fig": "1.1", "filename": "fig1.1.eps"},
            chapter_base_override=ch01_base,
        ),
    }


_CLASSIFICATION_CACHE: Optional[list[dict[str, Any]]] = None


def _load_classification_heuristics() -> list[dict[str, Any]]:
    global _CLASSIFICATION_CACHE
    if _CLASSIFICATION_CACHE is not None:
        return _CLASSIFICATION_CACHE
    path = os.path.join(os.path.dirname(__file__), "..", "domains", "projects", "classification.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            _CLASSIFICATION_CACHE = json.load(fh).get("heuristics", [])
    else:
        _CLASSIFICATION_CACHE = []
    return _CLASSIFICATION_CACHE


def _extract_figure_number(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(filename))[0]
    m = re.search(r"(?:fig(?:ure)?|f)[_\s\-]*(\d+(?:[.\-]\d+[a-zA-Z]?)?)", stem, re.IGNORECASE)
    if m:
        return m.group(1).replace("-", ".")
    m2 = re.search(r"(\d+[.\-]\d+[a-zA-Z]?)", stem)
    if m2:
        return m2.group(1).replace("-", ".")
    return ""


# Files that belong to a complete book (BEP: BCC, Keyword): own filename, same chapter folder as the book.
_BOOK_COMPANION_RES = {
    "bcc": re.compile(r"(?:^|[^a-z])bcc(?:[^a-z]|$)"),
    "keyword": re.compile(r"(?:^|[^a-z])key[_\s\-]*words?(?:[^a-z]|$)"),
}


def is_book_companion(part: Optional[str]) -> bool:
    return (part or "").strip().lower() in _BOOK_COMPANION_RES


def _book_companion_part(stem: str, rule: Optional[dict[str, Any]]) -> str:
    """The format's own BCC / Keyword part when the filename says so, else ''."""
    for part in ((rule or {}).get("parts") or {}):
        pattern = _BOOK_COMPANION_RES.get(part.lower())
        if pattern and pattern.search(stem):
            return part
    return ""


def classify_input(filename: str, rel_path: str = "", rule: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Guess {type, part, nn, letter, fig} for an uploaded input file.

    ``rule``: the client's naming format; lets BCC / Keyword files be recognised when the format has those parts."""
    fname = os.path.basename(filename)
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
    rel = (rel_path or filename).replace("\\", "/")

    if ext in {"doc", "docx", "rtf"}:
        ftype = "Manuscript"
    elif ext in {"indd", "idml", "indt"}:
        ftype = "Design"
    elif ext in {"png", "jpg", "jpeg", "gif", "tif", "tiff", "svg", "eps", "ai", "psd"}:
        ftype = "Art"
    elif ext == "pdf":
        ftype = "Art" if ("fig" in fname.lower() or "art" in rel.lower()) else "Other"
    else:
        ftype = "Other"
    # The cover's files: anything inside a folder named "Cover" / "Covers" (not a file name — "Cover_design.indd"
    # stays Design and a web cover in "Art Files" stays Art; the MA team can still set Type = Cover by hand)
    folders = [seg.strip().lower() for seg in rel.replace("\\", "/").split("/")[:-1]]
    if ftype != "Manuscript" and any(seg in ("cover", "covers") for seg in folders):
        ftype = "Cover"

    if ftype in {"Design", "Cover", "Other"}:
        return {"type": ftype, "part": "", "nn": "", "letter": "", "fig": ""}

    rules = _load_classification_heuristics()
    stem = os.path.splitext(fname)[0].lower()

    if ftype == "Manuscript":
        companion = _book_companion_part(stem, rule)
        if companion:
            return {"type": ftype, "part": companion, "nn": "", "letter": "", "fig": ""}

    def get_cat(s: str) -> str:
        for rule in rules:
            for p in rule.get("patterns", []):
                p_clean = p.lower()
                if (
                    re.search(r"(?:^|[^a-z])" + re.escape(p_clean) + r"(?:[^a-z]|$)", s)
                    or p_clean in s.split("_")
                    or p_clean in s.split("-")
                ):
                    return rule.get("category", "")
        return "Not Found"

    matched_cat = get_cat(stem)
    if matched_cat == "Not Found":
        for p_seg in reversed(rel.split("/")[:-1]):
            cat = get_cat(p_seg.lower())
            if cat != "Not Found":
                matched_cat = cat
                break

    part = "CH"
    nn = ""
    letter = ""
    fig = _extract_figure_number(fname) if ftype == "Art" else ""

    if matched_cat == "Front Matter" or re.search(r"(?:^|[^a-z])front[_\s\-]*matter(?:[^a-z]|$)", stem):
        part = "FM"
    elif matched_cat == "Back Matter" or re.search(r"(?:^|[^a-z])back[_\s\-]*matter(?:[^a-z]|$)", stem):
        part = "BM"
    elif matched_cat == "Appendix":
        part = "Appendix"
        m = re.search(r"app(?:endix)?[_\s\-]*([a-z0-9]+)\b", stem)
        letter = (m.group(1).upper() if m else "A")
    elif matched_cat == "Book":
        part = "Complete Book"
        nn = "00"
    else:
        # Check specific special part keywords
        if "index" in stem:
            part = "Index"
        elif "reference" in stem or re.search(r"\brefs?\b", stem):
            part = "Reference"
        elif "toc" in stem or "table of contents" in stem:
            part = "TOC"

    if part == "CH":
        for p_seg in reversed(rel.split("/")[:-1]):
            m = re.search(r"(?:chapter|chap|ch)[_\s\-]*(\d+)", p_seg.lower())
            if m:
                nn = f"{int(m.group(1)):02d}"
                break
        if not nn:
            nn = file_service.extract_chapter_number_from_filename(fname) or ""
        if not nn:
            m_stem = re.search(r"(?:chapter|chap|ch)[_\s\-]*(\d{1,3})(?!\d)", stem)
            if m_stem:
                nn = f"{int(m_stem.group(1)):02d}"
        if not nn and ftype == "Art" and fig:
            ch_m = re.match(r"^(\d+)", fig)
            if ch_m:
                nn = f"{int(ch_m.group(1)):02d}"
        if not nn:
            for p_seg in reversed(rel.split("/")[:-1]):
                nn = file_service.extract_chapter_number_from_filename(p_seg) or ""
                if nn:
                    break
        if nn and nn.isdigit():
            nn = f"{int(nn):02d}"

    # A manuscript file named "…sample…" (e.g. Blakey_Ch3_sample.docx) defaults to a Sample: CH nn / FM / BM / Book.
    if ftype == "Manuscript" and _SAMPLE_WORD_RE.search(stem):
        ftype = "Sample"
        letter = ""
        if part == "Complete Book":
            part, nn = "Book", ""
        elif part not in {"CH", "FM", "BM"}:
            part = "CH"

    return {"type": ftype, "part": part, "nn": nn, "letter": letter, "fig": fig}


def validate(
    rows: Iterable[dict[str, Any]],
    existing_chapters: Optional[set[str]] = None,
    existing_samples: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Validate naming rows: returns {errors: [...], warnings: [...], row_issues: {key: [...]}}.

    ``existing_samples``: sample chapters already on the project (not made by this batch) — a Sample row with the
    same name is an error."""
    errors: list[str] = []
    warnings: list[str] = []
    row_issues: dict[Any, list[str]] = {}
    seen_names: dict[str, list[Any]] = {}
    seen_ms_chapters: dict[str, list[Any]] = {}
    seen_samples: dict[str, list[Any]] = {}
    numbered: list[int] = []
    existing_norm = {(c or "").strip().lower() for c in (existing_chapters or set()) if c}
    existing_samples_norm = {(c or "").strip().lower() for c in (existing_samples or set()) if c}

    for idx, row in enumerate(rows):
        if row.get("not_needed"):
            continue
        key = row.get("file_id") if row.get("file_id") is not None else idx
        row_type = (row.get("type") or "Manuscript").strip()
        if row_type == "Other":
            continue
        new_name = (row.get("new_name") or "").strip()
        if not new_name:
            msg = "New filename is required."
            errors.append(msg)
            row_issues.setdefault(key, []).append(msg)
        else:
            if _INVALID_FILENAME_CHARS_RE.search(new_name):
                msg = f"Invalid filename characters in {new_name!r}."
                errors.append(msg)
                row_issues.setdefault(key, []).append(msg)
            seen_names.setdefault(new_name.lower(), []).append(key)

        if row_type == "Manuscript":
            part = (row.get("part") or "CH").strip()
            nn = (row.get("nn") or "").strip()
            ch_label = nn.zfill(2) if (part == "CH" and nn.isdigit()) else part
            if part == "Appendix":  # App A and App B are different chapters
                ch_label = f"App{(row.get('letter') or 'A').strip().upper()}"
            elif part == "PT" and nn:
                ch_label = f"PT{nn.zfill(2) if nn.isdigit() else nn}"
            if part == "CH" and nn.isdigit():
                numbered.append(int(nn))
            if ch_label:
                if ch_label.lower() in existing_norm:
                    msg = f"⚠ chapter {ch_label} already exists"
                    errors.append(msg)
                    row_issues.setdefault(key, []).append(msg)
                # A complete book can have several files in its folder; only their filenames must differ.
                if part != "Complete Book":
                    seen_ms_chapters.setdefault(ch_label.lower(), []).append((key, ch_label))
        elif row_type == "Sample":
            try:
                s_label = sample_chapter_label(row)
            except ValueError as exc:
                msg = str(exc)
                errors.append(msg)
                row_issues.setdefault(key, []).append(msg)
            else:
                if s_label.lower() in existing_samples_norm:
                    msg = f"⚠ sample {s_label} already exists"
                    errors.append(msg)
                    row_issues.setdefault(key, []).append(msg)
                seen_samples.setdefault(s_label.lower(), []).append((key, s_label))

    for low_name, keys in seen_names.items():
        if len(keys) > 1:
            msg = f"Duplicate filename: {low_name}"
            errors.append(msg)
            for k in keys:
                row_issues.setdefault(k, []).append(msg)

    for _low_ch, items in seen_ms_chapters.items():
        if len(items) > 1:
            msg = f"Duplicate chapter number: {items[0][1]}"
            errors.append(msg)
            for k, _ in items:
                row_issues.setdefault(k, []).append(msg)

    for _low_s, items in seen_samples.items():
        if len(items) > 1:
            msg = f"Duplicate sample: {items[0][1]}"
            errors.append(msg)
            for k, _ in items:
                row_issues.setdefault(k, []).append(msg)

    if numbered:
        uniq = sorted(set(numbered))
        missing = [f"{n:02d}" for n in range(uniq[0], uniq[-1] + 1) if n not in uniq]
        if missing:
            warnings.append(f"Chapter sequence gap: missing {', '.join(missing)}")

    return {"errors": errors, "warnings": warnings, "row_issues": row_issues}


def _normalize_match_stem(filename: str) -> str:
    base = os.path.basename((filename or "").replace("\\", "/"))
    stem = os.path.splitext(base)[0]
    stem = _SUFFIX_NOISE_RE.sub("", stem)
    stem = re.sub(r"\s+", "", stem).lower()
    return stem


def match_updated(uploaded_name: str, inputs: Iterable[Any]) -> Optional[Any]:
    """Match an uploaded file against existing input File records or dicts.

    Ignores extension, case, spaces, and suffixes _v2, _updated, _MA, _corrected.
    """
    target_key = _normalize_match_stem(uploaded_name)
    if not target_key:
        return None
    for item in inputs:
        fname = item.get("filename") if isinstance(item, dict) else getattr(item, "filename", "")
        if _normalize_match_stem(fname) == target_key:
            return item
    return None


def _parse_pattern_to_rule(job_folder_raw: str, file_name_raw: str, existing_rule: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    rule = dict(existing_rule or {
        "job_folder": "{author_last}_{job_no}",
        "chapter": "{isbn}_CH{nn}",
        "part": "",
        "parts": {"FM": "{isbn}_FM", "BM": "{isbn}_BM", "Index": "{isbn}_Index", "Reference": "{isbn}_Reference"},
        "art": "{base}_F{fig}",
        "manual": False,
        "case": "keep",
    })
    if job_folder_raw.strip():
        rule["job_folder"] = job_folder_raw.strip()
    fn = file_name_raw.strip()
    if fn.lower() in {"manual", "given by client", "client"}:
        rule["manual"] = True
        rule["chapter"] = ""
    elif fn:
        rule["manual"] = False
        rule["chapter"] = fn
    return rule


def parse_excel_import(content: bytes) -> list[dict[str, Any]]:
    """Parse Client-wise Details.xlsx layout: row 'Job folder', row 'File name', one column per client."""
    import openpyxl

    wb = openpyxl.load_workbook(BytesIO(content), data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []

    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    job_folder_row = None
    file_name_row = None
    notes_row = None
    for r in rows[1:]:
        label = str(r[0] or "").strip().lower()
        if "job folder" in label:
            job_folder_row = r
        elif "file name" in label or "filename" in label:
            file_name_row = r
        elif "note" in label:
            notes_row = r

    parsed: list[dict[str, Any]] = []
    for col_idx in range(1, len(header)):
        client_label = header[col_idx]
        if not client_label:
            continue
        jf = str(job_folder_row[col_idx] or "").strip() if job_folder_row and col_idx < len(job_folder_row) else ""
        fn = str(file_name_row[col_idx] or "").strip() if file_name_row and col_idx < len(file_name_row) else ""
        nt = str(notes_row[col_idx] or "").strip() if notes_row and col_idx < len(notes_row) else ""
        parsed.append({"name": client_label, "job_folder": jf, "chapter": fn, "notes": nt})
    return parsed


def diff_excel_import(db: Session, parsed_entries: list[dict[str, Any]]) -> dict[str, Any]:
    existing = {f.name.lower(): f for f in db.query(FileNamingFormat).all()}
    new_items: list[dict[str, Any]] = []
    changed_items: list[dict[str, Any]] = []
    unchanged_items: list[dict[str, Any]] = []

    for entry in parsed_entries:
        name = entry["name"]
        rec = existing.get(name.lower())
        if rec is None:
            rule = _parse_pattern_to_rule(entry["job_folder"], entry["chapter"])
            new_items.append({"name": name, "rule": rule, "notes": entry.get("notes") or ""})
        else:
            cur_rule = dict(rec.rule or {})
            next_rule = _parse_pattern_to_rule(entry["job_folder"], entry["chapter"], cur_rule)
            if next_rule.get("job_folder") != cur_rule.get("job_folder") or next_rule.get("chapter") != cur_rule.get("chapter") or bool(next_rule.get("manual")) != bool(cur_rule.get("manual")):
                changed_items.append({
                    "id": rec.id,
                    "name": rec.name,
                    "before": {"job_folder": cur_rule.get("job_folder"), "chapter": cur_rule.get("chapter"), "manual": bool(cur_rule.get("manual"))},
                    "after": {"job_folder": next_rule.get("job_folder"), "chapter": next_rule.get("chapter"), "manual": bool(next_rule.get("manual"))},
                    "rule": next_rule,
                })
            else:
                unchanged_items.append({"id": rec.id, "name": rec.name})
    return {"new": new_items, "changed": changed_items, "unchanged": unchanged_items}


def build_excel_export(formats: list[FileNamingFormat]) -> bytes:
    """Export FileNamingFormat rows in the Client-wise Details.xlsx layout."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "File Naming Formats"

    ordered = sorted(formats, key=lambda f: (0 if f.is_general else 1, f.name.lower()))
    ws.append(["Rule / Field"] + [f.name for f in ordered])
    ws.append(["Job folder"] + [str((f.rule or {}).get("job_folder") or "") for f in ordered])
    ws.append(["File name"] + ["manual" if (f.rule or {}).get("manual") else str((f.rule or {}).get("chapter") or "") for f in ordered])
    ws.append(["Notes"] + [str(f.notes or "") for f in ordered])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()

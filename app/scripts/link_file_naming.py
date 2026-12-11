"""Link seeded file_naming_formats to Client division codes by matching company / division names.

Usage:
    python -m app.scripts.link_file_naming           # dry-run (default)
    python -m app.scripts.link_file_naming --apply   # persist matched client_codes
"""
from __future__ import annotations

import argparse
import re
from typing import Optional

from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.database import SessionLocal
from app.domains.clients.models import Client, FileNamingFormat
from app.domains.workflow import access

# Known aliases from Client-wise Details.xlsx format names to client company/division keywords
_FORMAT_ALIASES: dict[str, list[str]] = {
    "jbl": ["jbl", "jones", "bartlett"],
    "bep": ["bep", "business expert"],
    "pelagic/crowood": ["pelagic", "crowood"],
    "lww": ["lww", "wolters kluwer", "lippincott"],
    "kh": ["kendall hunt", "kendall", "kh0"],
    "gw/waveland": ["goodheart", "gw", "waveland"],
    "hsp": ["hsp"],
    "springer": ["springer"],
    "psup": ["psup", "penn state"],
    "asbury": ["asbury"],
    "mattioli": ["mattioli"],
    "hk": ["hong kong", "hkup", "hk0"],
    "putman": ["putman"],
    "artech house": ["artech"],
    "archtype": ["archtype", "archetype"],
    "aspen": ["aspen"],
    "cgrn": ["cgrn", "common ground"],
    "emond": ["emond"],
    "class uk": ["class", "cluk"],
}


def _norm(val: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (val or "").lower()).strip()


def compute_links(db: Session) -> dict[str, object]:
    formats = db.query(FileNamingFormat).filter(FileNamingFormat.is_general == False).order_by(FileNamingFormat.id.asc()).all()  # noqa: E712
    clients = db.query(Client).filter(Client.active_status == True).order_by(Client.id.asc()).all()  # noqa: E712

    already_claimed: dict[str, str] = {}
    for fmt in formats:
        for code in fmt.client_codes or []:
            already_claimed[access.client_code_key(code)] = fmt.name

    matched: list[dict[str, object]] = []
    unmatched: list[str] = []

    for fmt in formats:
        aliases = _FORMAT_ALIASES.get(fmt.name.strip().lower(), [_norm(fmt.name)])
        hits: list[str] = []
        for c in clients:
            div = (c.division or "").strip()
            if not div:
                continue
            dkey = access.client_code_key(div)
            owner = already_claimed.get(dkey)
            if owner and owner != fmt.name:
                continue
            haystack = " ".join([_norm(c.company), _norm(c.name_company), _norm(div)])
            if any(re.search(r"(?:^|\b)" + re.escape(a), haystack) for a in aliases if a):
                if dkey not in {access.client_code_key(h) for h in hits}:
                    hits.append(div)
        if hits:
            for h in hits:
                already_claimed[access.client_code_key(h)] = fmt.name
            matched.append({"format": fmt, "codes": hits})
        else:
            if not (fmt.client_codes or []):
                unmatched.append(fmt.name)

    return {"matched": matched, "unmatched": unmatched}


def run_link(db: Session, *, apply: bool = False) -> dict[str, object]:
    result = compute_links(db)
    if apply:
        for item in result["matched"]:
            fmt: FileNamingFormat = item["format"]  # type: ignore[assignment]
            existing = list(fmt.client_codes or [])
            seen = {access.client_code_key(c) for c in existing}
            for code in item["codes"]:  # type: ignore[attr-defined]
                if access.client_code_key(code) not in seen:
                    existing.append(code)
                    seen.add(access.client_code_key(code))
            fmt.client_codes = existing
        db.commit()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Link file naming formats to client division codes.")
    parser.add_argument("--apply", action="store_true", help="Write matched client_codes to the database.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        res = run_link(db, apply=args.apply)
        mode = "APPLIED" if args.apply else "DRY-RUN"
        print(f"=== link_file_naming ({mode}) ===")
        print("Matched:")
        for item in res["matched"]:
            fmt = item["format"]
            print(f"  - {fmt.name}: {item['codes']}")
        if not res["matched"]:
            print("  (none)")
        print("Unmatched:")
        for name in res["unmatched"]:
            print(f"  - {name}")
        if not res["unmatched"]:
            print("  (none)")
    finally:
        db.close()


if __name__ == "__main__":
    main()

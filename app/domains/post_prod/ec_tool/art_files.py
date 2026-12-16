"""EC Tool art files (phase 3): match art files to the art-log figures and work out type, size and checks.

The browser reads each file's header (frontend features/ecTool/artHeaders.ts) and sends only the numbers:
    raster: {w, h, dpi, dpiGuess, mode: Bitmap|Gray|RGB|CMYK|Indexed, bits}
    vector: {vec: 1, wpt, hpt, mode: Spot|Gray|CMYK|Unknown, plates: [...]}
The art files themselves are never uploaded.

Assumptions shown in the approved sample (16-Dec-2026):
- size, DPI and colour mode go to column G (Instructions/Other Comments) after any note there;
- CP = colour photo (colour raster: TIFF/JPG/PNG/PSD); colour vector art (EPS/AI/PDF) → 4/c;
- 2/c only when a vector file names exactly two colour plates; 1-bit or black-only vector → 1/c; greyscale → BW.
"""

from __future__ import annotations

import re

ART_EXT = re.compile(r"\.(tiff?|jpe?g|png|eps|ai|pdf|psd)$", re.I)
JUNK = {"thumbs.db", ".ds_store", "desktop.ini"}
OLD_DIR = re.compile(r"(^|/)(old|archive|superseded|_?backup)(/|$)", re.I)
OLD_NAME = re.compile(r"_v\d+\.[^.]+$", re.I)
FIG_NAMED = re.compile(r"(?:fig(?:ure)?|^f)[\s_-]*0*(\d+)[\s._-]+0*(\d+)\s*[_-]?([a-z])?$", re.I)
FIG_BARE = re.compile(r"(?:^|[^\d])0*(\d+)[._-]0*(\d+)\s*[_-]?([a-z])?$", re.I)
CH_DIR = re.compile(r"ch(?:apter)?[\s_-]*0*(\d+)", re.I)
MIN_DPI = {"line": 1200, "photo": 300}


def parse_name(path: str) -> dict:
    """{ch, fig, part} from 'Ch08/Fig08_01a.tif'; {skip: why} for old versions / non-art; {ch?, unmatched: why}."""
    path = (path or "").replace("\\", "/")
    folder, _, name = path.rpartition("/")
    if name.lower() in JUNK or not ART_EXT.search(name):
        return {"skip": "not an art file"}
    if OLD_DIR.search(folder) or OLD_NAME.search(name):
        return {"skip": "old version (folder 'old' or _v1 in the name) — left out"}
    base = re.sub(r"\.[^.]+$", "", name)
    m = FIG_NAMED.search(base) or FIG_BARE.search(base)
    chf = CH_DIR.search(folder)
    if not m:
        return {"ch": int(chf.group(1)) if chf else None, "unmatched": "no figure number in the file name"}
    return {"ch": int(m.group(1)), "fig": f"{int(m.group(1))}.{int(m.group(2))}", "part": (m.group(3) or "").upper()}


def fig_key(label: str) -> str:
    """'8.1 A-D' / '1-1' → '8.1' / '1.1'."""
    first = (label or "").split()[0] if (label or "").split() else ""
    return re.sub(r"[\-–]", ".", first)


def legend_parts(label: str) -> int:
    m = re.search(r"\b([A-Z])\s*[-–]\s*([A-Z])\b", label or "")
    return ord(m[2]) - ord(m[1]) + 1 if m and m[2] >= m[1] else 0


def size_in(h: dict) -> tuple[float, float]:
    if h.get("vec"):
        return (h.get("wpt") or 0) / 72, (h.get("hpt") or 0) / 72
    dpi = h.get("dpi") or 72
    return (h.get("w") or 0) / dpi, (h.get("h") or 0) / dpi


def suggest(files: list[dict]) -> tuple[str, str]:
    """(art type, why) from the file headers; ('', '') when nothing could be read."""
    hs = [f["h"] for f in files if f.get("h")]
    if not hs:
        return "", ""
    modes = {h.get("mode") for h in hs}
    spot2 = next((h for h in hs if h.get("mode") == "Spot" and len(h.get("plates") or []) == 2), None)
    if spot2:
        return "2/c", "2 colour plates in the file (" + " + ".join(spot2["plates"]) + ")"
    if modes & {"CMYK", "RGB", "Indexed", "Spot"}:
        raster = any(not h.get("vec") and h.get("mode") not in ("Gray", "Bitmap") for h in hs)
        return ("CP", "colour raster image (photo)") if raster else ("4/c", "colour vector art (process plates)")
    if all(h.get("mode") == "Bitmap" or (h.get("vec") and h.get("mode") == "Gray") for h in hs):
        return "1/c", "black-only vector line art" if any(h.get("vec") for h in hs) else "1-bit line art"
    if "Gray" in modes:
        return "BW", "greyscale halftone"
    return "", "colour mode not read"


def _short(name: str) -> str:
    return name.replace("\\", "/").rpartition("/")[2]


def checks(row: dict) -> list[dict]:
    """[{level: 'rd'|'am'|'ok'|'bl', msg}] for one art-log row with its files."""
    out: list[dict] = []
    files = row.get("files") or []
    if not files:
        return [{"level": "bl", "msg": "pickup — no file needed"}] if row.get("pickup") else [{"level": "rd", "msg": "no art file"}]
    want = legend_parts(row.get("label", ""))
    got = len({f.get("part") or "" for f in files})
    stems = {re.sub(r"\.[^.]+$", "", _short(f["name"])).lower() for f in files}
    if want and got != want:
        out.append({"level": "am", "msg": f"legend has {want} parts, {got} file part(s) found"})
    if len(files) > 1 and len(stems) == 1:
        fmts = ", ".join(_short(f["name"]).rpartition(".")[2].upper() for f in files)
        out.append({"level": "am", "msg": f"same figure in {len(files)} formats ({fmts}) — which is final?"})
    elif not want and len(files) > 1:
        out.append({"level": "am", "msg": f"{len(files)} files for one figure — parts? ({', '.join(f.get('part') or '–' for f in files)})"})
    if row.get("pickup"):
        out.append({"level": "am", "msg": f"marked pickup ({row['pickup']}) but a file was supplied — new art or pickup?"})
    for f in files:
        h, n = f.get("h"), _short(f["name"])
        if not h:
            out.append({"level": "rd", "msg": f"{n}: could not read the file header"})
            continue
        if h.get("vec"):
            continue
        kind = "line" if h.get("mode") == "Bitmap" else "photo"
        if (h.get("dpi") or 0) < MIN_DPI[kind]:
            out.append({"level": "rd", "msg": f"{n}: {h.get('dpi')} dpi < {MIN_DPI[kind]} ({'line art' if kind == 'line' else 'photo'})"})
        if h.get("mode") == "RGB":
            out.append({"level": "am", "msg": f"{n}: RGB — convert to CMYK for print"})
        if h.get("dpiGuess"):
            out.append({"level": "am", "msg": f"{n}: no DPI in the file — 72 assumed"})
    return out or [{"level": "ok", "msg": "ok"}]


def size_text(row: dict) -> str:
    """Column G text: '7.0 × 5.3 in · 300 dpi · CMYK · TIFF' (first file; '· 3 files' for parts)."""
    files = [f for f in row.get("files") or [] if f.get("h")]
    if not files:
        return ""
    f, h = files[0], files[0]["h"]
    w, ht = size_in(h)
    ext = _short(f["name"]).rpartition(".")[2].upper()
    res = "vector" if h.get("vec") else f"{h.get('dpi')} dpi"
    more = f" · {len(row['files'])} files" if len(row["files"]) > 1 else ""
    return f"{w:.1f} × {ht:.1f} in · {res} · {h.get('mode')} · {ext}{more}"


def match(chapters: list[dict], files: list[dict]) -> dict:
    """Attach the files to the art rows of the chapters (in place) and return {chapters, unmatched, skipped}.

    files: [{name, h, assign_ch?, assign?, part?, skip?}] — assign / skip are the user's choices for unmatched files.
    Art types, notes and pickups already set on the rows are kept; only files / suggestion / checks / size change.
    """
    rows: dict[tuple[int, str], dict] = {}
    for c in chapters:
        for a in c.get("art") or []:
            a["files"] = []
            if c.get("n") is not None:
                rows.setdefault((c["n"], fig_key(a.get("label", ""))), a)
    unmatched, skipped = [], []
    for f in files:
        name = f.get("name") or ""
        p = parse_name(name)
        if f.get("skip"):
            skipped.append({"name": name, "why": "left out by you"})
            continue
        if f.get("assign"):
            p = {"ch": int(f.get("assign_ch") or str(f["assign"]).split(".")[0]), "fig": f["assign"], "part": (f.get("part") or "").upper()}
        if p.get("skip"):
            skipped.append({"name": name, "why": p["skip"]})
            continue
        row = rows.get((p.get("ch"), p.get("fig"))) if p.get("fig") else None
        if row is not None:
            row["files"].append({"name": name, "part": p.get("part", ""), "h": f.get("h")})
        else:
            why = p.get("unmatched") or (f"Figure {p['fig']} has no legend in Chapter {p['ch']}" if p.get("fig") else "no chapter")
            unmatched.append({"name": name, "h": f.get("h"), "ch": p.get("ch"), "why": why})

    for c in chapters:
        flags = [x for x in c.get("flags") or [] if x.get("area") != "Art files"]
        for a in c.get("art") or []:
            a["files"].sort(key=lambda x: x.get("part") or "")
            a["sug"], a["sug_why"] = suggest(a["files"])
            a["checks"] = checks(a)
            a["size"] = size_text(a)
            for k in a["checks"]:
                if k["level"] in ("rd", "am"):
                    flags.append({"area": "Art files", "msg": f"Figure {a.get('label', '')}: {k['msg']}", "done": False})
        for u in unmatched:
            if u["ch"] == c.get("n"):
                flags.append({"area": "Art files", "msg": f"{_short(u['name'])}: not matched — {u['why']}; assign it in the Art log", "done": False})
        c["flags"] = flags
    return {"chapters": chapters, "unmatched": unmatched, "skipped": skipped}

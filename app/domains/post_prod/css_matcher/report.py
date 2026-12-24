"""
report.py
---------
Turns the raw diff + checks into (a) a JSON structure the React UI renders,
(b) a self-contained HTML report for sharing/archiving, and (c) a flat CSV log
for QA tracking. All three are derived from the same ``build_report`` result so
they never disagree.
"""

from __future__ import annotations

import csv
import datetime as _dt
import html
import io
import re

from .css_diff import (
    ADDITIONAL_MARKER_RE,
    VERSION_BANNER_RE,
    compare,
    parse_css,
)
from .epub_utils import EpubInfo, check_sidecars
from .epub_validate import summarize_validation, validate_epub


SEVERITY = {
    "encoding": "error",
    "missing": "warning",
    "modified": "warning",
    "additional_marked": "info",
    "additional_unmarked": "warning",
    "sidecar_missing": "error",
    "version_mismatch": "info",
    "undefined_class": "info",
}


def build_report(
    epub: EpubInfo,
    master_text: str,
    package_filenames=None,
    expected_sidecars=None,
    epub_bytes=None,
    only_used_classes: bool = False,
) -> dict:
    package_filenames = package_filenames or []

    master_rules = parse_css(master_text)
    master_version = _banner_version(master_text)

    # Choose the primary stylesheet (largest .css in the EPUB).
    sheets = sorted(epub.stylesheets, key=lambda s: len(s.text), reverse=True)
    primary = sheets[0] if sheets else None

    report = {
        "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "epub": {
            "title": epub.title,
            "identifier": epub.identifier,
            "file_count": len(epub.filenames),
            "stylesheet_count": len(epub.stylesheets),
            "primary_stylesheet": primary.path if primary else None,
        },
        "master": {"version": master_version},
        "summary": {},
        "sidecar_checks": [],
        "encoding_checks": [],
        "version_check": {},
        "rule_diffs": [],
        "undefined_classes": [],
        "validation": {"issues": [], "summary": {}},
    }

    # --- EPUB spec/accessibility validation --------------------------------
    if epub_bytes is not None:
        v_issues = validate_epub(epub_bytes)
        report["validation"] = {
            "issues": v_issues,
            "summary": summarize_validation(v_issues),
        }

    # --- internal find #1: sidecar / delivery manifest checks ---------------
    for c in check_sidecars(package_filenames, expected_sidecars):
        report["sidecar_checks"].append(
            {
                "name": c.name,
                "found": c.found,
                "location": c.location,
                "severity": "ok" if c.found else SEVERITY["sidecar_missing"],
                "note": (
                    f"{c.name} present in delivery package."
                    if c.found
                    else f"{c.name} not found in the delivery package (queried and missing)."
                ),
            }
        )

    # --- encoding check (bonus real defect) --------------------------------
    for s in epub.stylesheets:
        report["encoding_checks"].append(
            {
                "path": s.path,
                "encoding": s.encoding,
                "is_utf8": s.is_utf8,
                "bad_byte_offset": s.bad_byte_offset,
                "severity": "ok" if s.is_utf8 else SEVERITY["encoding"],
                "note": (
                    "Valid UTF-8."
                    if s.is_utf8
                    else f"Not UTF-8 (decoded as {s.encoding}); first invalid "
                    f"byte at offset {s.bad_byte_offset}. Re-save as UTF-8."
                ),
            }
        )

    # --- version banner check ----------------------------------------------
    epub_version = _banner_version(primary.text) if primary else None
    report["version_check"] = {
        "master_version": master_version,
        "epub_version": epub_version,
        "match": (epub_version == master_version) if epub_version else False,
        "severity": "ok"
        if epub_version == master_version
        else SEVERITY["version_mismatch"],
        "note": (
            "Stylesheet version banner matches Master."
            if epub_version == master_version
            else f"Version banner differs (Master: {master_version!r} vs EPUB: {epub_version!r})."
        ),
    }

    # --- internal finds #2 and #3: rule-level diff -------------------------
    diffs = compare(master_rules, parse_css(primary.text), primary.text) if primary else []
    has_marker = bool(ADDITIONAL_MARKER_RE.search(primary.text)) if primary else False

    used_classes_set = set(epub.used_classes or [])
    for d in diffs:
        if only_used_classes:
            selector_classes = re.findall(r"\.([A-Za-z_-][A-Za-z0-9_-]*)", d.selector or "")
            if selector_classes and not any(c in used_classes_set for c in selector_classes):
                continue
        entry = {
            "media": d.media,
            "selector": d.selector,
            "status": d.status,
        }
        if d.status == "modified":
            entry["severity"] = SEVERITY["modified"]
            entry["changes"] = [
                {
                    "property": dd.prop,
                    "master": dd.master_value,
                    "epub": dd.epub_value,
                    "kind": dd.kind,
                }
                for dd in d.decl_diffs
            ]
            entry["declarations"] = [
                {"property": p, "value": v} for p, v in d.epub_declarations
            ]
            entry["master_declarations"] = [
                {"property": p, "value": v} for p, v in d.master_declarations
            ]
        elif d.status == "matched":
            entry["severity"] = "ok"
            entry["declarations"] = [
                {"property": p, "value": v} for p, v in d.epub_declarations
            ]
            entry["master_declarations"] = [
                {"property": p, "value": v} for p, v in d.master_declarations
            ]
            entry["note"] = "Matched"
        elif d.status == "additional":
            entry["after_marker"] = d.after_marker
            entry["severity"] = (
                SEVERITY["additional_marked"]
                if d.after_marker
                else SEVERITY["additional_unmarked"]
            )
            entry["declarations"] = [
                {"property": p, "value": v} for p, v in d.epub_declarations
            ]
            entry["note"] = (
                "Declared below the '/* additional css */' marker (documented custom style)."
                if d.after_marker
                else "Extra selector not in master and NOT under the '/* additional css */' marker."
            )
        elif d.status == "missing":
            entry["severity"] = SEVERITY["missing"]
            entry["declarations"] = [
                {"property": p, "value": v} for p, v in d.master_declarations
            ]
        report["rule_diffs"].append(entry)

    report["has_additional_marker"] = has_marker

    # --- undefined class usage (bonus) -------------------------------------
    defined = _defined_class_names(master_rules + [r for s in epub.stylesheets for r in parse_css(s.text)])
    for cls in sorted(epub.used_classes):
        if cls and cls not in defined:
            report["undefined_classes"].append(
                {"class": cls, "severity": SEVERITY["undefined_class"]}
            )

    # --- summary counts -----------------------------------------------------
    report["summary"] = _summarize(report)
    return report


def _summarize(report: dict) -> dict:
    rd = report["rule_diffs"]
    vsum = report.get("validation", {}).get("summary", {})
    counts = {
        "matched": sum(1 for r in rd if r["status"] == "matched"),
        "modified": sum(1 for r in rd if r["status"] == "modified"),
        "missing": sum(1 for r in rd if r["status"] == "missing"),
        "additional_marked": sum(
            1 for r in rd if r["status"] == "additional" and r.get("after_marker")
        ),
        "additional_unmarked": sum(
            1 for r in rd if r["status"] == "additional" and not r.get("after_marker")
        ),
        "sidecar_missing": sum(
            1 for c in report["sidecar_checks"] if not c["found"]
        ),
        "encoding_errors": sum(
            1 for c in report["encoding_checks"] if not c["is_utf8"]
        ),
        "undefined_classes": len(report["undefined_classes"]),
        "validation_errors": vsum.get("errors", 0),
        "validation_warnings": vsum.get("warnings", 0),
    }
    errors = (
        counts["sidecar_missing"]
        + counts["encoding_errors"]
        + counts["validation_errors"]
    )
    warnings = (
        counts["modified"]
        + counts["missing"]
        + counts["additional_unmarked"]
        + counts["validation_warnings"]
    )
    counts["errors"] = errors
    counts["warnings"] = warnings
    counts["infos"] = counts["additional_marked"] + counts["undefined_classes"]
    counts["verdict"] = (
        "FAIL" if errors else ("REVIEW" if warnings else "PASS")
    )
    return counts


def _banner_version(text: str):
    m = VERSION_BANNER_RE.search(text or "")
    return m.group(2) if m else None


def _defined_class_names(rules) -> set:
    names = set()
    import re as _re

    for r in rules:
        for cls in _re.findall(r"\.([A-Za-z_][\w-]*)", r.selector):
            names.add(cls)
    return names


# --------------------------------------------------------------------------- #
# Renderers
# --------------------------------------------------------------------------- #

def _fmt_csv_status(val: str) -> str:
    low = (val or "").strip().lower()
    if low == "ok":
        return "OK"
    if low == "utf-8":
        return "UTF-8"
    return low.title() if low else ""


def to_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Input Selector (Master)", "EPUB Selector", "Status", "Media", "Detail / Warning Remarks"])

    for c in report["sidecar_checks"]:
        w.writerow(["—", c["name"], _fmt_csv_status(c["severity"]), "", c["note"]])
    for c in report["encoding_checks"]:
        w.writerow(["—", c["path"], _fmt_csv_status(c["severity"]), "", c["note"]])

    vc = report["version_check"]
    w.writerow(["Stylesheet Banner", "Stylesheet Banner", _fmt_csv_status(vc["severity"]), "", vc["note"]])

    for r in report["rule_diffs"]:
        media = r.get("media") or ""
        if r["status"] == "matched":
            w.writerow([r["selector"], r["selector"], "Matched", media, "—"])
        elif r["status"] == "modified":
            details = []
            for ch in r["changes"]:
                if ch["kind"] == "changed":
                    details.append(f"{ch['property']}: {ch['epub']}; (Changed from {ch['master']})")
                elif ch["kind"] == "added":
                    details.append(f"{ch['property']}: {ch['epub']}; (Property added)")
                elif ch["kind"] == "removed":
                    details.append(f"Property {ch['property']} (Master value: {ch['master']}) was removed")
            w.writerow([r["selector"], r["selector"], "Warning", media, " | ".join(details)])
        elif r["status"] == "additional":
            decls = "; ".join(f"{d['property']}: {d['value']}" for d in r["declarations"])
            tag = "[Documented Custom Style] " if r.get("after_marker") else "[Unmarked Custom Style] "
            w.writerow(["—", r["selector"], _fmt_csv_status(r["severity"]), media, f"{tag}{decls}"])
        elif r["status"] == "missing":
            decls = "; ".join(f"{d['property']}: {d['value']}" for d in r["declarations"])
            w.writerow([r["selector"], "—", _fmt_csv_status(r["severity"]), media, f"Selector absent from EPUB stylesheet: {decls}"])

    for u in report["undefined_classes"]:
        w.writerow(["—", "." + u["class"], _fmt_csv_status(u["severity"]), "", "Used in HTML, not defined in CSS"])

    for i in report.get("validation", {}).get("issues", []):
        w.writerow(["—", i["location"], _fmt_csv_status(i["level"]), i["code"], i["message"]])
    return buf.getvalue()


def to_html(report: dict) -> str:
    e = html.escape
    s = report["summary"]
    verdict = s["verdict"]
    verdict_color = {"PASS": "#1b7a43", "REVIEW": "#8a5a00", "FAIL": "#b3261e"}[verdict]

    def badge(sev, label=None):
        lbl = label or sev.title()
        color = {
            "error": "#b3261e",
            "warning": "#8a5a00",
            "info": "#3b5ba5",
            "ok": "#1b7a43",
            "matched": "#1b7a43",
            "additional": "#3b5ba5",
            "missing": "#b3261e",
        }.get(sev.lower(), "#666")
        return (f'<span class="badge" style="background:{color}">'
                f'{e(lbl)}</span>')

    rows = []
    for c in report["sidecar_checks"]:
        cat = "ok" if c["found"] else "sidecar_missing"
        rows.append(f"<tr data-cat='{cat}'><td>&mdash;</td><td><code>{e(c['name'])}</code></td>"
                    f"<td>{badge(c['severity'], 'Found' if c['found'] else 'Missing')}</td><td></td><td>{e(c['note'])}</td></tr>")
    meta_items = []
    for c in report["encoding_checks"]:
        meta_items.append(
            f"<span><strong>Encoding (<code>{e(c['path'])}</code>):</strong> "
            f"{badge(c['severity'], 'UTF-8' if c['is_utf8'] else 'Error')} {e(c['note'])}</span>"
        )
    vc = report["version_check"]
    meta_items.append(
        f"<span><strong>Stylesheet Banner:</strong> "
        f"{badge(vc['severity'], 'Matching' if vc['match'] else 'Mismatch')} {e(vc['note'])}</span>"
    )
    meta_bar_html = f"<div class='meta-bar' style='display:flex;flex-wrap:wrap;gap:16px;align-items:center;margin:8px 0 12px;padding:10px 14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;font-size:13px;'>{' '.join(meta_items)}</div>"

    for r in report["rule_diffs"]:
        media = e(r.get("media") or "")
        sel = f"<code>{e(r['selector'])}</code>"
        if r["status"] == "matched":
            rows.append(f"<tr data-cat='matched'><td>{sel}</td><td>{sel}</td>"
                        f"<td>{badge('matched', 'Matched')}</td><td>{media}</td><td>&mdash;</td></tr>")
        elif r["status"] == "modified":
            details = []
            for ch in r["changes"]:
                if ch["kind"] == "changed":
                    details.append(
                        f"<code>{e(ch['property'])}: {e(str(ch['epub']))};</code> "
                        f"<span class='remark remark-warn'>Changed from <code>{e(str(ch['master']))}</code></span>"
                    )
                elif ch["kind"] == "added":
                    details.append(
                        f"<code>{e(ch['property'])}: {e(str(ch['epub']))};</code> "
                        f"<span class='remark remark-warn'>Added property (not in Master)</span>"
                    )
                elif ch["kind"] == "removed":
                    details.append(
                        f"<code>{e(ch['property'])}: {e(str(ch['master']))};</code> "
                        f"<span class='remark remark-warn'>Removed from EPUB stylesheet</span>"
                    )
            detail_str = "<br>".join(details)
            rows.append(f"<tr data-cat='modified'><td>{sel}</td><td>{sel}</td>"
                        f"<td>{badge('warning', 'Warning')}</td><td>{media}</td><td>{detail_str}</td></tr>")
        elif r["status"] == "additional":
            cat = "additional_marked" if r.get("after_marker") else "additional_unmarked"
            decls = "; ".join(f"<code>{e(d['property'])}: {e(d['value'])}</code>" for d in r["declarations"])
            tag_lbl = "Documented Custom Style" if r.get("after_marker") else "Unmarked Custom Style"
            tag_cls = "remark-info" if r.get("after_marker") else "remark-warn-strong"
            detail_str = f"<span class='remark {tag_cls}'>{e(tag_lbl)}</span> &mdash; {decls}" if decls else f"<span class='remark {tag_cls}'>{e(tag_lbl)}</span>"
            rows.append(f"<tr data-cat='{cat}'><td>&mdash;</td><td>{sel}</td>"
                        f"<td>{badge('additional', 'Additional (Marked)' if r.get('after_marker') else 'Additional (Unmarked)')}</td>"
                        f"<td>{media}</td><td>{detail_str}</td></tr>")
        elif r["status"] == "missing":
            decls = "; ".join(f"<code>{e(d['property'])}: {e(d['value'])}</code>" for d in r["declarations"])
            detail_str = f"<span class='remark remark-err'>Selector absent from EPUB stylesheet</span> &mdash; {decls}" if decls else "<span class='remark remark-err'>Selector absent from EPUB stylesheet</span>"
            rows.append(f"<tr data-cat='missing'><td>{sel}</td><td>&mdash;</td>"
                        f"<td>{badge('missing', 'Missing')}</td><td>{media}</td><td>{detail_str}</td></tr>")

    for u in report["undefined_classes"]:
        rows.append(f"<tr data-cat='undefined_class'><td>&mdash;</td><td><code>.{e(u['class'])}</code></td>"
                    f"<td>{badge(u['severity'], 'Undefined Class')}</td><td></td>"
                    f"<td><span class='remark remark-muted'>Used in HTML, not defined in CSS</span></td></tr>")

    for i in report.get("validation", {}).get("issues", []):
        lvl = (i.get("level") or "info").lower()
        cat = "validation_error" if lvl == "error" else ("validation_warning" if lvl == "warning" else "validation_info")
        rows.append(f"<tr data-cat='{cat}'><td>&mdash;</td><td><code>{e(i['location'])}</code></td>"
                    f"<td>{badge(i['level'], 'Validation ' + i['level'].title())}</td>"
                    f"<td><code>{e(i['code'])}</code></td><td>{e(i['message'])}</td></tr>")

    total_rows = len(rows)
    generated_display = e(str(report["generated_at"]).replace("T", " "))
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>EPUB CSS Match Report - {e(report['epub']['title'] or 'Untitled')}</title>
<style>
 body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;margin:24px 32px;color:#0f172a;background:#f8fafc;line-height:1.45}}
 h1{{font-size:22px;font-weight:700;margin:0 0 6px;color:#0f172a;letter-spacing:-0.01em}}
 .sub{{color:#475569;font-size:13px;margin-bottom:16px}}
 .verdict{{display:inline-block;padding:6px 14px;border-radius:6px;color:#fff;font-weight:700;
   background:{verdict_color};font-size:13px;letter-spacing:.04em}}
 .cards{{display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:8px;margin:16px 0}}
 .card{{font-family:inherit;color:inherit;border:1px solid #e2e8f0;border-radius:8px;padding:10px clamp(6px,0.8vw,12px);min-width:0;background:#fff;
   cursor:pointer;transition:all .15s ease;user-select:none;text-align:left;box-shadow:0 1px 2px rgba(15,23,42,.04);
   display:flex;flex-direction:column;justify-content:space-between}}
 .card:hover{{border-color:#94a3b8;box-shadow:0 4px 10px rgba(15,23,42,.08);transform:translateY(-1px)}}
 .card.active{{border-color:#0f766e;background:#f0fdfa;box-shadow:0 0 0 2px rgba(15,118,110,.2)}}
 .card b{{font-size:clamp(16px,1.5vw,22px);font-weight:700;display:block;color:#0f172a;line-height:1.2;margin-bottom:4px}}
 .card span{{color:#475569;font-size:clamp(10px,0.78vw,12px);font-weight:500;line-height:1.25;display:block}}
 @media (max-width:760px){{.cards{{display:flex;flex-wrap:nowrap;overflow-x:auto;padding-bottom:4px}} .card{{flex:0 0 auto;min-width:108px}}}}
 .badge{{display:inline-block;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:600;color:#fff;letter-spacing:.02em;white-space:nowrap}}
 .toolbar{{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:14px 0}}
 .toolbar-left{{display:flex;align-items:center;gap:10px;font-size:13px;font-weight:500;color:#475569}}
 .reset-btn{{font-family:inherit;padding:5px 12px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;cursor:pointer;font-size:12px;font-weight:600;color:#334155}}
 .reset-btn:hover{{background:#f1f5f9}}
 .search-box{{font-family:inherit;padding:7px 12px;border:1px solid #cbd5e1;border-radius:6px;font-size:13px;min-width:260px;background:#fff;color:#0f172a}}
 .search-box:focus{{outline:none;border-color:#0f766e;box-shadow:0 0 0 2px rgba(15,118,110,.15)}}
 table{{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,.06)}}
 th,td{{border:1px solid #e2e8f0;padding:8px 10px;text-align:left;vertical-align:top}}
 th{{background:#f1f5f9;font-weight:600;color:#334155;position:sticky;top:0;z-index:1}}
 tbody tr:hover{{background:#f8fafc}}
 code{{font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;font-size:12px;background:#f1f5f9;padding:2px 5px;border-radius:4px;color:#0f172a}}
 .remark{{font-size:12px;margin-left:4px}}
 .remark-warn{{color:#8a5a00}}
 .remark-warn-strong{{color:#8a5a00;font-weight:600;margin-left:0}}
 .remark-info{{color:#3b5ba5;font-weight:500;margin-left:0}}
 .remark-err{{color:#b3261e;font-weight:600;margin-left:0}}
 .remark-muted{{color:#64748b;margin-left:0}}
 .empty-row td{{text-align:center;padding:28px;color:#64748b;font-style:italic}}
</style></head><body>
<h1>EPUB CSS Match Report</h1>
<div class="sub">{e(report['epub']['title'] or 'Untitled')} &middot; {e(report['epub']['identifier'] or '')}
 &middot; Generated {generated_display} &middot; Master v{e(str(report['master']['version']))}</div>
<div class="verdict">{verdict}</div>
<div class="cards">
 <button type="button" class="card active" data-filter="all"><b>{total_rows}</b><span>All Entries</span></button>
 <button type="button" class="card" data-filter="matched"><b>{s.get('matched',0)}</b><span>Matched Selectors</span></button>
 <button type="button" class="card" data-filter="modified"><b>{s['modified']}</b><span>Value Changes</span></button>
 <button type="button" class="card" data-filter="additional_marked"><b>{s['additional_marked']}</b><span>Additional (Marked)</span></button>
 <button type="button" class="card" data-filter="additional_unmarked"><b>{s['additional_unmarked']}</b><span>Additional (Unmarked)</span></button>
 <button type="button" class="card" data-filter="missing"><b>{s['missing']}</b><span>Missing Selectors</span></button>
 <button type="button" class="card" data-filter="undefined_class"><b>{len(report.get('undefined_classes', []))}</b><span>Undefined Classes</span></button>
 <button type="button" class="card" data-filter="encoding_error"><b>{s['encoding_errors']}</b><span>Encoding Errors</span></button>
 <button type="button" class="card" data-filter="sidecar_missing"><b>{s['sidecar_missing']}</b><span>Sidecar Missing</span></button>
 <button type="button" class="card" data-filter="validation_error"><b>{s.get('validation_errors',0)}</b><span>Validation Errors</span></button>
 <button type="button" class="card" data-filter="validation_warning"><b>{s.get('validation_warnings',0)}</b><span>Validation Warnings</span></button>
</div>
<div class="toolbar">
 <div class="toolbar-left">
  <span id="rowCountLabel">Showing {total_rows} of {total_rows} entries</span>
  <button type="button" class="reset-btn" id="resetBtn" style="display:none;">Show All</button>
 </div>
 <input type="text" id="searchInput" class="search-box" placeholder="Search selector, property, or remark..." />
</div>
{meta_bar_html}
<table><thead><tr><th>Input Selector (Master)</th><th>EPUB Selector</th><th>Status</th><th>Media Query</th><th>Detail / Warning Remarks</th></tr></thead>
<tbody id="reportBody">{''.join(rows)}
<tr id="emptyRow" class="empty-row" style="display:none;"><td colspan="5">No matching entries for the selected filter.</td></tr>
</tbody></table>
<script>
(function() {{
  var activeFilter = 'all';
  var cards = document.querySelectorAll('.card[data-filter]');
  var tbody = document.getElementById('reportBody');
  var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr[data-cat]'));
  var emptyRow = document.getElementById('emptyRow');
  var rowCountLabel = document.getElementById('rowCountLabel');
  var resetBtn = document.getElementById('resetBtn');
  var searchInput = document.getElementById('searchInput');

  function applyFilter() {{
    var q = (searchInput.value || '').trim().toLowerCase();
    var visible = 0;
    for (var i = 0; i < rows.length; i++) {{
      var r = rows[i];
      var cat = r.getAttribute('data-cat') || '';
      var matchCat = (activeFilter === 'all') || (cat === activeFilter);
      var matchText = !q || (r.textContent || '').toLowerCase().indexOf(q) !== -1;
      if (matchCat && matchText) {{
        r.style.display = '';
        visible++;
      }} else {{
        r.style.display = 'none';
      }}
    }}
    emptyRow.style.display = visible === 0 ? '' : 'none';
    rowCountLabel.textContent = 'Showing ' + visible + ' of ' + rows.length + ' entries';
    resetBtn.style.display = (activeFilter !== 'all' || q) ? '' : 'none';
    for (var j = 0; j < cards.length; j++) {{
      var c = cards[j];
      if (c.getAttribute('data-filter') === activeFilter) {{
        c.classList.add('active');
      }} else {{
        c.classList.remove('active');
      }}
    }}
  }}

  for (var i = 0; i < cards.length; i++) {{
    cards[i].addEventListener('click', function() {{
      var f = this.getAttribute('data-filter');
      activeFilter = (activeFilter === f && f !== 'all') ? 'all' : f;
      applyFilter();
    }});
  }}

  resetBtn.addEventListener('click', function() {{
    activeFilter = 'all';
    searchInput.value = '';
    applyFilter();
  }});

  searchInput.addEventListener('input', applyFilter);
}})();
</script>
</body></html>"""

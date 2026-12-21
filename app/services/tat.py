"""Stage TAT (turnaround) rules — one formula for the server, mirrored in frontend/src/utils/tat.ts.

A rule (StageMaster.tat_rule, or StageMaster.client_tat[client_code]) is a dict:

    kind        days | pages_per_day | pages_per_week | counts_per_day | corrections
    levels      [L1, L2, L3]  days (kind=days) or the rate per level (pages, corrections)
    fallback_days [L1, L2, L3]  page kinds / counts: days used while the chapter has no count yet
    basis       ms_pages | proof_pages   page kinds: which page count is used
    per_days    corrections: "250 corrections in 2 days" -> levels=[250,...], per_days=2
    estimate    corrections: count planned with until the real one is entered on the move
    counts      counts_per_day: [{key, label, levels:[r1,r2,r3]}]  e.g. redraws 10/day + conversions 40/day
    extra_days  added on top (e.g. "+ 1 day checking")
    min_days    lower bound (0 allows "Same day")

Level index: project Composition / chapter complexity Low -> 0 (L1), High -> 2 (L3), anything else -> 1 (L2).
Days are working days; the planner turns them into dates (Sundays and 2nd/4th Saturdays off).
Both implementations are checked against tests/fixtures/tat_cases.json.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

KINDS = ("days", "pages_per_day", "pages_per_week", "counts_per_day", "corrections")
KIND_LABELS = {
    "days": "Fixed days",
    "pages_per_day": "Pages / day",
    "pages_per_week": "Pages / week",
    "counts_per_day": "Counts / day",
    "corrections": "Corrections",
}
PAGE_KINDS = ("pages_per_day", "pages_per_week")
# tat_counts.counts key holding the art count the PM planned for an art chapter (all kinds together).
ART_PLANNED_KEY = "art_planned"


def fmt_n(v: Any) -> str:
    """150 -> "150", 37.5 -> "37.5", 2.0 -> "2" (same as the TS side's String(n))."""
    if v is None:
        return ""
    f = float(v)
    return str(int(f)) if f.is_integer() else repr(round(f, 4)).rstrip("0").rstrip(".")


def level_index(composition: Optional[str]) -> int:
    c = (composition or "").strip().lower()
    if c in ("low", "simple", "level 1", "l1", "1"):
        return 0
    if c in ("high", "complex", "level 3", "l3", "3"):
        return 2
    if c in ("high complex", "level 4", "l4", "4"):
        return 3
    if c in ("special", "level 5", "l5", "5"):
        return 4
    return 1


def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


def _three(v: Any) -> list[Optional[float]]:
    vals = list(v) if isinstance(v, (list, tuple)) else []
    vals = (vals + [None, None, None, None, None])[:5]
    return [_num(x) for x in vals]


def normalize_rule(raw: Any) -> Optional[dict]:
    """Validate/clean a rule from the API. None/{} -> None. Raises ValueError with a readable message."""
    if raw in (None, {}, ""):
        return None
    if not isinstance(raw, dict):
        raise ValueError("TAT must be an object")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise ValueError(f"Unknown TAT type '{kind}'")
    rule: dict[str, Any] = {"kind": kind, "levels": _three(raw.get("levels"))}
    if kind in PAGE_KINDS:
        rule["basis"] = "proof_pages" if raw.get("basis") == "proof_pages" else "ms_pages"
    if kind == "pages_per_week":
        tol = _num(raw.get("week_tolerance_pct"))
        if tol is not None:
            if tol > 100:
                raise ValueError("Allowed over % must be between 0 and 100")
            rule["week_tolerance_pct"] = tol
    if kind in PAGE_KINDS or kind == "counts_per_day":
        fb = _three(raw.get("fallback_days"))
        if any(x is not None for x in fb):
            rule["fallback_days"] = fb
    if kind == "corrections":
        rule["per_days"] = _num(raw.get("per_days")) or 1
        est = _num(raw.get("estimate"))
        rule["estimate"] = est if est is not None else (rule["levels"][0] or 0)
    if kind == "counts_per_day":
        counts = []
        for c in raw.get("counts") or []:
            if not isinstance(c, dict) or not str(c.get("key") or "").strip():
                continue
            counts.append({"key": str(c["key"]).strip(), "label": str(c.get("label") or c["key"]).strip(),
                           "levels": _three(c.get("levels"))})
        if not counts:
            raise ValueError("Counts / day needs at least one count (e.g. image conversions per day)")
        rule["counts"] = counts
    elif all(x is None for x in rule["levels"]):
        raise ValueError("Enter the TAT for at least one level")
    extra = _num(raw.get("extra_days"))
    if extra:
        rule["extra_days"] = extra
    mn = _num(raw.get("min_days"))
    if mn is not None:
        rule["min_days"] = mn
    return rule


def legacy_rule(stage: Any) -> Optional[dict]:
    """The rule today's sla_level*/pages_level* columns describe (planning keeps exactly the same dates)."""
    sla = [getattr(stage, f"sla_level{i}", None) for i in (1, 2, 3, 4, 5)]
    pages = [getattr(stage, f"pages_level{i}", None) for i in (1, 2, 3, 4, 5)]
    if any(p for p in pages):
        rule = {"kind": "pages_per_day", "levels": _three(pages), "basis": "ms_pages"}
        if any(s is not None for s in sla):
            rule["fallback_days"] = _three(sla)
        return rule
    if any(s is not None for s in sla):
        return {"kind": "days", "levels": _three(sla)}
    return None


def _client_key(code: Any) -> str:
    return re.sub(r"\s+", "", str(code or "")).lower()


def effective_rule(stage: Any, client_code: Optional[str] = None) -> Optional[dict]:
    """Client override, else the stage's own rule, else the legacy columns."""
    if stage is None:
        return None
    if client_code:
        want = _client_key(client_code)
        for code, rule in (getattr(stage, "client_tat", None) or {}).items():
            if _client_key(code) == want and rule:
                return rule
    return getattr(stage, "tat_rule", None) or legacy_rule(stage)


def _lv(levels: Any, level: int) -> Optional[float]:
    vals = _three(levels)
    v = vals[level] if 0 <= level < 5 else None
    if v is None:  # fall back to the nearest filled level (L2 -> L1 -> L3 -> L4 -> L5)
        for alt in (1, 0, 2, 3, 4):
            if vals[alt] is not None:
                return vals[alt]
    return v


WEEK_DAYS = 5  # a TAT week = 5 working days after the start day
DEFAULT_WEEK_TOLERANCE_PCT = 10


def week_count(pages: float, rate: float, tolerance: float = DEFAULT_WEEK_TOLERANCE_PCT / 100.0) -> int:
    """Weeks for one weekly group: "around" `rate` pages (up to rate × (1 + tolerance)) is 1 week."""
    if not rate:
        return 1
    return max(1, math.ceil(round(pages / (rate * (1 + tolerance)), 6)))


def week_tolerance(rule: Optional[dict]) -> float:
    tol = _num((rule or {}).get("week_tolerance_pct"))
    return (DEFAULT_WEEK_TOLERANCE_PCT if tol is None else tol) / 100.0


def week_groups(pages: list[float], rate: float, tolerance: float = DEFAULT_WEEK_TOLERANCE_PCT / 100.0) -> list[list[int]]:
    """Pack chapters (in order) into weekly groups of *around* `rate` pages.

    A chapter joins the current group when the total ends closer to `rate` with it than without it and stays
    within rate × (1 + tolerance); otherwise it starts the next group. A chapter above that limit is a group by
    itself. Returns the chapter indexes per group. Mirrored in frontend/src/utils/tat.ts weekGroups().
    """
    limit = rate * (1 + tolerance)
    groups: list[list[int]] = []
    total = 0.0
    open_group = False
    for i, p in enumerate(pages):
        p = p or 0
        fits = open_group and total + p <= limit + 1e-9 and abs(rate - (total + p)) <= abs(rate - total) + 1e-9
        if not fits:
            groups.append([])
            total = 0.0
        groups[-1].append(i)
        total += p
        open_group = p <= limit
    return groups


def daily_page_norm(rule: Optional[dict], level: int) -> Optional[float]:
    """Pages per working day for the page kinds (pages/week -> rate / 5); None for the others."""
    if not rule or rule.get("kind") not in PAGE_KINDS:
        return None
    rate = _lv(rule.get("levels"), level)
    if not rate:
        return None
    return rate / 5 if rule["kind"] == "pages_per_week" else rate


def _days_word(d: float) -> str:
    return "Same day" if d == 0 else f"{fmt_n(d)} day" + ("" if d == 1 else "s")


def stage_days(rule: Optional[dict], level: int, chapter: Optional[dict] = None) -> tuple[Optional[float], str, bool]:
    """(working days, explanation, estimated) for one chapter.

    chapter: {pages, proof_pages, counts: {key: n}, corrections: n}. Missing counts use fallback_days / estimate.
    """
    if not rule:
        return None, "", False
    ch = chapter or {}
    kind = rule.get("kind")
    days: Optional[float] = None
    how = ""
    estimated = False
    if kind == "days":
        days = _lv(rule.get("levels"), level)
        how = _days_word(days) if days is not None else ""
    elif kind in PAGE_KINDS:
        rate = _lv(rule.get("levels"), level)
        proof = rule.get("basis") == "proof_pages"
        pages = _num(ch.get("proof_pages")) if proof else None
        pp_label = "proof pp" if proof and pages else "pp"
        if pages is None:
            pages = _num(ch.get("pages"))
        if rate and pages:
            if kind == "pages_per_week":
                # 1 week per `rate` pages, due 5 working days after the start (start day = day 1, so +1)
                weeks = week_count(pages, rate, week_tolerance(rule))
                days = WEEK_DAYS * weeks + 1
                how = (f"{fmt_n(pages)} {pp_label}, {fmt_n(rate)}/week → {weeks} week{'s' if weeks != 1 else ''}"
                       f" (due {WEEK_DAYS * weeks} working days after start)")
            else:
                days = max(1, math.ceil(pages / rate))
                how = f"{fmt_n(pages)} {pp_label} ÷ {fmt_n(rate)}/day = {fmt_n(days)} d"
        else:
            days = _lv(rule.get("fallback_days"), level)
            if days is not None:
                how = f"no page count — {fmt_n(days)} d default"
    elif kind == "counts_per_day":
        counts = ch.get("counts") or {}
        parts, total, have = [], 0.0, False
        for c in rule.get("counts") or []:
            rate = _lv(c.get("levels"), level)
            n = _num(counts.get(c["key"]))
            if n is None or not rate:
                continue
            have = True
            total += n / rate
            parts.append(f"{fmt_n(n)} {c.get('label') or c['key']} ÷ {fmt_n(rate)}/day")
        # Only the planned art total is known (PM's Art rows): use the slowest count rate, so the plan is not short.
        planned = _num(counts.get(ART_PLANNED_KEY))
        rates = [r for r in (_lv(c.get("levels"), level) for c in rule.get("counts") or []) if r]
        if not have and planned is not None and rates:
            rate = min(rates)
            have = True
            total = planned / rate
            parts.append(f"{fmt_n(planned)} art ÷ {fmt_n(rate)}/day")
        if have:
            days = max(1, math.ceil(round(total, 6)))
            how = " + ".join(parts) + f" = {fmt_n(days)} d"
        else:
            days = _lv(rule.get("fallback_days"), level)
            if days is not None:
                how = f"no counts yet — {fmt_n(days)} d default"
    elif kind == "corrections":
        rate = _lv(rule.get("levels"), level)
        per = _num(rule.get("per_days")) or 1
        n = _num(ch.get("corrections"))
        if n is None:
            n = _num(rule.get("estimate"))
            estimated = True
        if rate and n is not None:
            days = math.ceil(round(n / rate * per, 6))
            how = f"{'Est. ' if estimated else ''}{fmt_n(n)} corrections ÷ {fmt_n(rate)} per {fmt_n(per)} days = {fmt_n(days)} d"
    if days is None:
        return None, how, estimated
    extra = _num(rule.get("extra_days")) or 0
    if extra:
        days += extra
        how += f" + {fmt_n(extra)} d = {fmt_n(days)} d"
    mn = _num(rule.get("min_days"))
    if mn is not None and days < mn:
        days = mn
        how += f" (min {fmt_n(mn)} d)"
    return days, how, estimated


def tat_summary(rule: Optional[dict], level: Optional[int] = None) -> str:
    """Short text for headers/lists: "150 pgs/week", "250 corrections / 2 days", "2d"."""
    if not rule:
        return ""
    kind = rule.get("kind")
    lv = (lambda xs: _lv(xs, level)) if level is not None else (lambda xs: _three(xs)[0] if _three(xs)[0] is not None else _lv(xs, 1))
    extra = _num(rule.get("extra_days"))
    tail = f" + {fmt_n(extra)}d" if extra else ""
    if kind == "days":
        v = lv(rule.get("levels"))
        return (f"{fmt_n(v)}d" if v is not None else "") + tail
    if kind in PAGE_KINDS:
        v = lv(rule.get("levels"))
        unit = "week" if kind == "pages_per_week" else "day"
        proof = "proof " if rule.get("basis") == "proof_pages" else ""
        return f"{fmt_n(v)} {proof}pgs/{unit}{tail}" if v is not None else tail
    if kind == "counts_per_day":
        return " + ".join(f"{fmt_n(lv(c.get('levels')))} {c.get('label') or c['key']}/day" for c in rule.get("counts") or []) + tail
    if kind == "corrections":
        return f"{fmt_n(lv(rule.get('levels')))} corrections / {fmt_n(rule.get('per_days') or 1)} days{tail}"
    return ""


def sync_legacy_fields(stage: Any, rule: Optional[dict]) -> None:
    """Keep sla_level*/pages_level* in step with the rule for code that still reads them."""
    if not rule:
        return
    kind = rule["kind"]
    for i in range(5):
        if kind == "days":
            lv_list = rule.get("levels") or []
            sla = lv_list[i] if i < len(lv_list) else None
        else:
            sla, _, _ = stage_days(rule, i, {})
        setattr(stage, f"sla_level{i + 1}", int(math.ceil(sla)) if sla is not None else None)
        norm = daily_page_norm(rule, i)
        setattr(stage, f"pages_level{i + 1}", int(round(norm)) if norm else None)


# ── Reading the TAT text of an Excel sheet ─────────────────────────────────────────────────────

_NUM = r"(\d+(?:\.\d+)?)"


def parse_tat_text(text: Any) -> Optional[dict]:
    """"125 pages/day", "150 pages/week", "250 corrections in 2 days", "40 pages/day + 1 day checking",
    "2 weeks", "Same day", "1", "2 days after printer", "Within 3 days after Final XML",
    "10 simple redraws/day + 40 image conversions/day". None when the text can't be read."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return {"kind": "days", "levels": [float(text)] * 3}
    s = str(text).strip().lower()
    if not s:
        return None
    s = s.replace("per day", "/day").replace("per week", "/week").replace(" a day", "/day")
    if re.fullmatch(_NUM, s):
        return {"kind": "days", "levels": [float(s)] * 3}
    if re.search(r"\bsame\s*day\b", s):
        return {"kind": "days", "levels": [0.0] * 3, "min_days": 0.0}
    m = re.search(_NUM + r"\s*corrections?\s*(?:in|/|per)\s*" + _NUM + r"\s*days?", s)
    if m:
        n = float(m.group(1))
        return {"kind": "corrections", "levels": [n] * 3, "per_days": float(m.group(2)), "estimate": n}
    if "/day" in s:
        # "10 simple redraws/40 image conversions/day": each "N label" in the list is a per-day count
        s = re.sub(_NUM + r"(\s*[a-z][a-z ]*?)\s*/\s*(?=\d)",
                   lambda m: m.group(0) if re.search(r"pages?$", m.group(2).strip()) else f"{m.group(1)}{m.group(2)}/day + ",
                   s)
    counts = re.findall(_NUM + r"\s*([a-z][a-z ]*?)\s*/\s*day", s)
    counts = [(n, lab.strip()) for n, lab in counts if not re.search(r"pages?$", lab.strip())]
    if counts:
        out = []
        for n, lab in counts:
            key = "conversions" if "conver" in lab else ("redraws" if "redraw" in lab else re.sub(r"\W+", "_", lab).strip("_"))
            out.append({"key": key, "label": lab, "levels": [float(n)] * 3})
        rule = {"kind": "counts_per_day", "levels": [None, None, None], "counts": out}
        extra = re.search(r"\+\s*" + _NUM + r"\s*days?", s)
        if extra:
            rule["extra_days"] = float(extra.group(1))
        return rule
    m = re.search(_NUM + r"\s*(proof\s*)?pages?\s*/\s*(day|week)", s)
    if m:
        rule = {"kind": "pages_per_week" if m.group(3) == "week" else "pages_per_day",
                "levels": [float(m.group(1))] * 3, "basis": "proof_pages" if m.group(2) else "ms_pages"}
        extra = re.search(r"\+\s*" + _NUM + r"\s*days?", s)
        if extra:
            rule["extra_days"] = float(extra.group(1))
        return rule
    m = re.search(_NUM + r"\s*weeks?", s)
    if m:
        return {"kind": "days", "levels": [float(m.group(1)) * 5] * 3}
    m = re.search(_NUM + r"\s*(?:working\s*)?days?", s)
    if m:
        return {"kind": "days", "levels": [float(m.group(1))] * 3}
    return None

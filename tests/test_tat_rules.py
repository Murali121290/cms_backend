"""Stage TAT rules (app.services.tat): shared fixture cases, sheet parsing, per-client lookup, legacy rules."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import tat

CASES = json.loads((Path(__file__).parent / "fixtures" / "tat_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_fixture_cases(case):
    days, how, estimated = tat.stage_days(case["rule"], case["level"], case["chapter"])
    assert days == case["days"]
    assert how == case["how"]
    assert estimated == case.get("estimated", False)


# The updated Springer sheet (Springer-stage master), TAT column as typed
SPRINGER_SHEET = [
    ("Job Initiation", "2 days", ("days", 2)),
    ("Manuscript Analysis", "2 days", ("days", 2)),
    ("Pre-editing", "125 pages/day", ("pages_per_day", 125)),
    ("Mechanical editing", "125 pages/day", ("pages_per_day", 125)),
    ("PM review of ME", "1 day", ("days", 1)),
    ("Copyediting", "150 pages/week", ("pages_per_week", 150)),
    ("CE review by internal CE", "125 pages/day", ("pages_per_day", 125)),
    ("XML Conversion", "200 pages/day", ("pages_per_day", 200)),
    ("Typesetting", "50 pages/day", ("pages_per_day", 50)),
    ("R1 from AU", "2 weeks", ("days", 10)),
    ("R2 proofs", "250 corrections in 2 days", ("corrections", 250)),
    ("R2 Editorial proof reading", "80 proof pages/day", ("pages_per_day", 80)),
    ("R2 EPR PM review", "1 days", ("days", 1)),
    ("Indexing", "40 pages/day + 1 day checking", ("pages_per_day", 40)),
    ("R2 corrections To PM", 1, ("days", 1)),
    ("rPTR", "4 days", ("days", 4)),
    ("rPTR corrections by comp", "Same day", ("days", 0)),
    ("Final XML", "2 days after printer", ("days", 2)),
    ("Billing", "Within 3 days after Final XM", ("days", 3)),
]


@pytest.mark.parametrize("stage,text,expected", SPRINGER_SHEET, ids=[r[0] for r in SPRINGER_SHEET])
def test_every_springer_tat_text_is_read(stage, text, expected):
    rule = tat.parse_tat_text(text)
    assert rule is not None, stage
    assert (rule["kind"], rule["levels"][0]) == expected
    assert tat.normalize_rule(rule)["kind"] == expected[0]


def test_parsed_details():
    assert tat.parse_tat_text("80 proof pages/day")["basis"] == "proof_pages"
    idx = tat.parse_tat_text("40 pages/day + 1 day checking")
    assert idx["extra_days"] == 1
    assert tat.stage_days(idx, 1, {"pages": 78})[0] == 3
    corr = tat.parse_tat_text("250 corrections in 2 days")
    assert (corr["per_days"], corr["estimate"]) == (2, 250)
    art = tat.parse_tat_text("Varies per count (10 simple redraws/40 image conversions per day)")
    assert art is None or art["kind"] in ("counts_per_day", "days")
    art2 = tat.parse_tat_text("10 simple redraws/day + 40 image conversions/day")
    assert art2["kind"] == "counts_per_day"
    assert [c["key"] for c in art2["counts"]] == ["redraws", "conversions"]
    assert tat.parse_tat_text("ask the PM") is None
    assert tat.parse_tat_text("") is None


def _stage(**kw):
    base = dict(sla_level1=None, sla_level2=None, sla_level3=None, pages_level1=None, pages_level2=None,
                pages_level3=None, tat_rule=None, client_tat={})
    base.update(kw)
    return SimpleNamespace(**base)


def test_legacy_rule_keeps_todays_numbers():
    days_only = _stage(sla_level1=1, sla_level2=2, sla_level3=3)
    assert tat.effective_rule(days_only) == {"kind": "days", "levels": [1, 2, 3, None, None]}
    paged = _stage(sla_level1=2, sla_level2=3, sla_level3=5, pages_level1=120, pages_level2=100, pages_level3=80)
    rule = tat.effective_rule(paged)
    assert rule["kind"] == "pages_per_day" and rule["levels"] == [120, 100, 80, None, None]
    assert tat.stage_days(rule, 1, {"pages": 250})[0] == 3       # ceil(250/100)
    assert tat.stage_days(rule, 1, {})[0] == 3                    # no pages -> L2 SLA days
    assert tat.effective_rule(_stage()) is None


def test_client_rule_overrides_the_default():
    springer = {"kind": "pages_per_week", "levels": [150, 150, 150]}
    st = _stage(sla_level1=5, sla_level2=7, sla_level3=10, client_tat={"SPR001": springer})
    assert tat.effective_rule(st, "spr 001") == springer
    assert tat.effective_rule(st, "LWW")["kind"] == "days"
    assert tat.effective_rule(st)["kind"] == "days"
    own = {"kind": "days", "levels": [1, 1, 1]}
    st.tat_rule = own
    assert tat.effective_rule(st, "LWW") == own


def test_week_groups_around_the_weekly_rate():
    # your example: 100+50 | 70+80 | 97+50=147 | 130+29=159
    assert tat.week_groups([100, 50, 70, 80, 97, 50, 130, 29], 150, 0.10) == [[0, 1], [2, 3], [4, 5], [6, 7]]
    # 147 + 12 = 159 is further from 150 than 147 -> the 12 starts the next group
    assert tat.week_groups([97, 50, 12], 150, 0.10) == [[0, 1], [2]]
    # never above 150 + 10% (165)
    assert tat.week_groups([100, 70], 150, 0.10) == [[0], [1]]
    assert tat.week_groups([100, 60], 150, 0.10) == [[0, 1]]   # 160 is within 165 and closer than 100
    # no tolerance -> never above 150
    assert tat.week_groups([130, 29], 150, 0.0) == [[0], [1]]
    # a big chapter is a group by itself
    assert tat.week_groups([20, 220, 30], 150, 0.10) == [[0], [1], [2]]


def test_week_tolerance_is_kept_and_checked():
    assert tat.normalize_rule({"kind": "pages_per_week", "levels": [150] * 3, "week_tolerance_pct": 5})["week_tolerance_pct"] == 5
    assert "week_tolerance_pct" not in tat.normalize_rule({"kind": "pages_per_week", "levels": [150] * 3})
    with pytest.raises(ValueError):
        tat.normalize_rule({"kind": "pages_per_week", "levels": [150] * 3, "week_tolerance_pct": 150})


def test_normalize_rejects_bad_rules():
    with pytest.raises(ValueError):
        tat.normalize_rule({"kind": "weekly"})
    with pytest.raises(ValueError):
        tat.normalize_rule({"kind": "days", "levels": [None, None, None]})
    with pytest.raises(ValueError):
        tat.normalize_rule({"kind": "counts_per_day", "levels": [], "counts": []})
    assert tat.normalize_rule(None) is None
    r = tat.normalize_rule({"kind": "corrections", "levels": [250, "250", 250], "per_days": 2})
    assert r["levels"] == [250, 250, 250, None, None] and r["estimate"] == 250


def test_sync_legacy_fields():
    st = _stage()
    tat.sync_legacy_fields(st, {"kind": "pages_per_week", "levels": [150, 150, 150], "fallback_days": [3, 3, 3]})
    assert (st.pages_level1, st.sla_level2) == (30, 3)
    tat.sync_legacy_fields(st, {"kind": "days", "levels": [2, 2, 2]})
    assert (st.sla_level1, st.pages_level1) == (2, None)
    tat.sync_legacy_fields(st, {"kind": "corrections", "levels": [250] * 3, "per_days": 2, "estimate": 250})
    assert st.sla_level1 == 2


def test_summary_text():
    assert tat.tat_summary({"kind": "pages_per_week", "levels": [150] * 3}) == "150 pgs/week"
    assert tat.tat_summary({"kind": "corrections", "levels": [250] * 3, "per_days": 2}) == "250 corrections / 2 days"
    assert tat.tat_summary({"kind": "pages_per_day", "levels": [40] * 3, "extra_days": 1}) == "40 pgs/day + 1d"
    assert tat.tat_summary({"kind": "days", "levels": [5, 7, 10]}, 1) == "7d"

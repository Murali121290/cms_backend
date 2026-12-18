"""EC Tool projects: batches merged into a project, versioned outputs, access by client, dashboard (synthetic files only)."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import pytest

pytest.importorskip("openpyxl")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from starlette.datastructures import UploadFile  # noqa: E402

import app.models  # noqa: E402,F401  (every mapper, so Client's relationships resolve)
from app.domains.auth.rbac_config import get_user_permissions, has_ec_tool_access  # noqa: E402
from app.domains.clients.models import Client  # noqa: E402
from app.domains.post_prod.ec_tool import projects_api as api  # noqa: E402
from app.domains.post_prod.ec_tool.extract import analyze_files  # noqa: E402
from app.domains.post_prod.ec_tool.models import EcBatch, EcFile, EcProject, EcRun  # noqa: E402
from app.domains.post_prod.ec_tool.projects import apply_batch, plan_batch, unique_rels  # noqa: E402
from test_ec_tool import _docx, _p  # noqa: E402


def _user(uid=1, name="pm1", role="Project Manager", access=("KLUPA02",)):
    return SimpleNamespace(id=uid, username=name, first_name=name.upper(), last_name="", role=role, designation=role,
                           customer_access=list(access), access_level=None, additional_roles=[], roles=[], team=None, additional_teams=[])


def _chapter_bytes(tmp, n: int, title: str, legend: str = "A heart.", extra: str = "") -> bytes:
    body = [_p(f"<CN>Chapter {n}"), _p(f"<CT>{title}"), _p("Body text " * 300 + extra), _p("Figure Legends"),
            _p(f"Figure {n}.1. {legend} (From Smith J. Hearts. Philadelphia: Wolters; 2020.)"),
            _p(f"Figure {n}.2. Another view.")]
    return _docx(tmp / f"c{n}_{abs(hash(title + extra)) % 9999}.docx", body).read_bytes()


def _per_file(tmp, items):
    paths = []
    for name, data in items:
        p = tmp / name
        p.write_bytes(data)
        paths.append(p)
    return analyze_files(paths, rels={str(p): p.name for p in paths})


# ---- access rule (User details: client access)

def test_ec_tool_access_is_pms_mapped_to_wkh():
    assert has_ec_tool_access(_user())
    assert has_ec_tool_access(_user(role="Senior Account Manager", access=("Wolters Kluwer Health",)))
    assert not has_ec_tool_access(_user(role="Language Editor"))  # WKH access but not a PM
    assert not has_ec_tool_access(_user(access=("SPRNY00",)))  # a PM, but not mapped to WKH
    assert "access_ec_tool" in get_user_permissions(_user())
    assert "access_ec_tool" not in get_user_permissions(_user(role="Language Editor"))
    assert has_ec_tool_access(_user(role="Admin", access=()))


# ---- merging batches (pure)

def test_batches_merge_keeps_edits_and_asks_on_repeats(tmp_path):
    setup = {"structure": "ch"}
    b1 = _per_file(tmp_path, [("Chapter 1.docx", _chapter_bytes(tmp_path, 1, "Intro")), ("Chapter 2.docx", _chapter_bytes(tmp_path, 2, "Heart"))])
    st, s1 = apply_batch({}, b1, {}, setup, 1)
    assert [c["sheet"] for c in st["chapters"]] == ["Ch 1", "Ch 2"] and s1["new"] == ["Ch 1", "Ch 2"]
    # the user's step 2 edits
    st["chapters"][0]["art"][0]["type"] = "4/c"
    st["chapters"][1]["art"][0]["type"] = "BW"
    st["chapters"][1]["art"][1]["pickup"] = "Pick up from old ed"

    b2 = _per_file(tmp_path, [("Chapter 2.docx", _chapter_bytes(tmp_path, 2, "Heart", "A revised heart.", extra="more ")),
                              ("Chapter 3.docx", _chapter_bytes(tmp_path, 3, "Lungs"))])
    unique_rels(st["files"], b2, 2)
    assert "Chapter 2 (batch 2).docx" in [f["rel"] for f in b2]  # same path as batch 1 → renamed, both kept
    plan = plan_batch(st, b2, "ch")
    assert [c["key"] for c in plan["conflicts"]] == ["ch:0002"] and plan["new_keys"] == ["ch:0003"]

    rep, sr = apply_batch(st, [dict(f) for f in b2], {"ch:0002": "replace"}, setup, 2)
    by = {c["sheet"]: c for c in rep["chapters"]}
    assert list(by) == ["Ch 1", "Ch 2", "Ch 3"]
    assert (sr["new"], sr["replaced"], sr["kept"]) == (["Ch 3"], ["Ch 2"], ["Ch 1"])
    assert by["Ch 1"]["art"][0]["type"] == "4/c"  # untouched chapter: edits kept
    assert by["Ch 2"]["art"][0]["type"] == "BW" and by["Ch 2"]["art"][1]["pickup"] == "Pick up from old ed"  # edits put back
    assert by["Ch 2"]["files"] == ["Chapter 2 (batch 2).docx"] and by["Ch 2"]["batch"] == 2
    assert sr["dropped_old"] == ["Chapter 2.docx"]

    keep, sk = apply_batch(st, [dict(f) for f in b2], {"ch:0002": "keep"}, setup, 2)
    by = {c["sheet"]: c for c in keep["chapters"]}
    assert by["Ch 2"]["files"] == ["Chapter 2.docx"] and by["Ch 2"]["batch"] == 1
    assert sk["not_used"] == ["Chapter 2 (batch 2).docx"] and sk["kept"] == ["Ch 1", "Ch 2"]


# ---- the API: project → batch (read) → merge → output v1 → batch 2 → v2, dashboard

@pytest.fixture()
def env(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'ec.db'}")
    for t in (Client.__table__, EcProject.__table__, EcBatch.__table__, EcRun.__table__, EcFile.__table__):
        t.create(eng, checkfirst=True)
    S = sessionmaker(bind=eng)
    monkeypatch.setattr(api, "SESSION", S)
    monkeypatch.setattr(api, "RUN_INLINE", True)
    monkeypatch.setenv("EC_TOOL_STORE", str(tmp_path / "store"))
    db = S()
    db.add(Client(id=11, category_type="organization", contact_type="Customer", company="Wolters Kluwer Health",
                  division="KLUPA02", email="x@example.com"))
    db.add(Client(id=12, category_type="organization", contact_type="Customer", company="Other Press", division="OTH01",
                  email="y@example.com"))
    db.commit()
    yield db
    db.close()


def _upload(items):
    return [UploadFile(file=io.BytesIO(data), filename=name) for name, data in items]


def _batch(db, pid, user, items, label=""):
    return asyncio.run(api.add_batch(pid, files=_upload(items), label=label, ai=False, db=db, user=user))


def _dash(db, user, **kw):
    args = dict(days=30, date_from="", date_to="", user_id=None, client="", project_id=None, status="", limit=100, offset=0)
    args.update(kw)
    return api.dashboard(**args, db=db, user=user)


def test_project_flow(env, tmp_path):
    db, pm = env, _user()
    assert [c["code"] for c in api.clients(db=db, user=pm)] == ["KLUPA02"]  # only clients in the user's access
    with pytest.raises(HTTPException) as e:
        api.create_project(api.ProjectIn(client_id=12, title="Not mine"), db=db, user=pm)
    assert e.value.status_code == 403
    p = api.create_project(api.ProjectIn(client_id=11, title="Sports Rehab", edition="4", isbn="978-1-23", expected_chapters=3,
                                         setup={"structure": "ch"}), db=db, user=pm)
    pid = p["id"]
    assert p["client"] == "Wolters Kluwer Health" and p["isbn"] == "978123" and p["can_edit"]

    c1, c2 = _chapter_bytes(tmp_path, 1, "Intro"), _chapter_bytes(tmp_path, 2, "Heart")
    r = _batch(db, pid, pm, [("Chapter 1.docx", c1), ("Chapter 2.docx", c2)], "Batch 1")
    run = api.get_run(r["run"]["id"], db=db, user=pm)
    assert run["status"] == "done" and run["chapters"] == 2 and run["batch"]["status"] == "review"
    assert run["batch"]["summary"]["plan"]["conflicts"] == []
    m = api.merge_batch(r["batch"]["id"], api.MergeIn(), db=db, user=pm)
    assert m["summary"]["new"] == ["Ch 1", "Ch 2"]

    # step 2 edit saved, then output v1
    st = api.get_state(pid, db=db, user=pm)
    st["chapters"][0]["art"][0]["type"] = "4/c"
    api.put_state(pid, api.StateIn(chapters=st["chapters"]), db=db, user=pm)
    out1 = asyncio.run(api.build_project(pid, book="", size_to_g=True, db=db, user=pm))
    assert out1["version"] == 1 and out1["figures"]["sheets"] == 2 and out1["previous"] is None

    # batch 2: the same Ch 1 file again, a revised Ch 2, and a new Ch 3
    chk = api.precheck(pid, api.PrecheckIn(files=[{"name": "Chapter 1.docx", "sha256": api.store.sha256(c1)},
                                                  {"name": "Chapter 2 rev.docx"}, {"name": "Chapter 3.docx"}]), db=db, user=pm)
    assert [x["state"] for x in chk] == ["same", "repeat", "new"]
    r2 = _batch(db, pid, pm, [("Chapter 1.docx", c1), ("Chapter 2.docx", _chapter_bytes(tmp_path, 2, "Heart", "Revised.", "x ")),
                              ("Chapter 3.docx", _chapter_bytes(tmp_path, 3, "Lungs"))])
    assert r2["batch"]["summary"]["duplicates"] == ["Chapter 1.docx"]  # same bytes: stored, not read again
    plan = api.get_batch(r2["batch"]["id"], db=db, user=pm)["batch"]["summary"]["plan"]
    assert [c["sheet"] for c in plan["conflicts"]] == ["Ch 2"]
    m2 = api.merge_batch(r2["batch"]["id"], api.MergeIn(decisions={"ch:0002": "replace"}), db=db, user=pm)
    assert (m2["summary"]["new"], m2["summary"]["replaced"], m2["summary"]["kept"]) == (["Ch 3"], ["Ch 2"], ["Ch 1"])
    assert api.get_state(pid, db=db, user=pm)["chapters"][0]["art"][0]["type"] == "4/c"
    out2 = asyncio.run(api.build_project(pid, book="", size_to_g=True, db=db, user=pm))
    assert out2["version"] == 2 and out2["figures"]["sheets"] == 3 and out2["previous"]["sheets"] == 2

    detail = api.get_project(pid, db=db, user=pm)
    states = {(f["name"], f["state"]) for f in detail["files"] if f["role"] == "input"}
    assert ("Chapter 2.docx", "replaced") in states and ("Chapter 1.docx", "duplicate") in states
    assert [f["version"] for f in detail["files"] if f["role"] == "output"] == [1, 2]
    assert detail["project"]["latest_version"] == 2 and not detail["project"]["output_stale"]
    assert [b["n"] for b in detail["batches"]] == [2, 1] and detail["batches"][0]["output_version"] == 2
    out_file = next(f for f in detail["files"] if f["version"] == 2)
    assert str(api.download(out_file["id"], db=db, user=pm).path).endswith(out_file["name"])

    # dashboard: 2 reads + 2 builds, chapters 2 + 2 (Ch 2 and Ch 3 read in batch 2)
    d = _dash(db, pm)
    assert d["kpis"]["runs"] == 4 and d["kpis"]["chapters"] == 4 and d["kpis"]["failed"] == 0
    assert sum(x["runs"] for x in d["per_day"]) == 4 and len(d["per_day"]) == 30
    assert _dash(db, pm, status="failed")["kpis"]["runs"] == 0
    assert _dash(db, pm, project_id=pid)["total"] == 4

    # another PM mapped to WKH: sees it in Team, cannot change it; a PM of another client does not see it
    other = _user(2, "pm2")
    assert [x["id"] for x in api.list_projects(scope="team", db=db, user=other)] == [pid]
    assert api.list_projects(scope="me", db=db, user=other) == []
    with pytest.raises(HTTPException) as e:
        api.patch_project(pid, api.ProjectPatch(title="x"), db=db, user=other)
    assert e.value.status_code == 403
    stranger = _user(3, "pm3", access=("OTH01",))
    with pytest.raises(HTTPException) as e:
        api.get_project(pid, db=db, user=stranger)
    assert e.value.status_code == 404
    assert _dash(db, stranger)["kpis"]["runs"] == 0


def test_failed_read_is_recorded(env):
    db, pm = env, _user()
    pid = api.create_project(api.ProjectIn(client_id=11, title="Broken"), db=db, user=pm)["id"]
    r = _batch(db, pid, pm, [("notes.txt", b"not a chapter")])
    run = api.get_run(r["run"]["id"], db=db, user=pm)
    assert run["status"] == "failed" and "Word" in run["error"] and run["finished_at"]
    assert run["batch"]["status"] == "failed"
    assert _dash(db, pm)["kpis"]["failed"] == 1
    api.discard_batch(r["batch"]["id"], db=db, user=pm)
    base = api.store.project_dir(pid)
    assert base in api.store.inside(base, "../../etc/passwd").parents  # a climbing name stays inside the project folder
    assert ".." not in api.store.safe_rel("..\\..\\etc/passwd")

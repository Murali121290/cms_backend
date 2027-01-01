"""EC Tool chapter review (31-Dec-2026): OnlyOffice config, saved versions, review additions, re-read, ZIP delivery."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

pytest.importorskip("openpyxl")

from fastapi import HTTPException  # noqa: E402

from app.domains.post_prod.ec_tool import projects_api as api  # noqa: E402
from app.domains.post_prod.ec_tool import review_api as rv  # noqa: E402
from app.domains.post_prod.ec_tool.models import EcFile  # noqa: E402
from test_ec_projects import _batch, _chapter_bytes, _user, env  # noqa: E402,F401  (env: the projects test database)


def _req(origin="http://localhost:8080", body=None):
    async def _json():
        return body or {}
    return SimpleNamespace(headers={"origin": origin}, json=_json)


@pytest.fixture()
def project(env, tmp_path):
    db, pm = env, _user()
    p = api.create_project(api.ProjectIn(client_id=11, title="Review Book", setup={"structure": "ch"}), db=db, user=pm)
    r = _batch(db, p["id"], pm, [("Chapter 1.docx", _chapter_bytes(tmp_path, 1, "Intro"))])
    api.merge_batch(r["batch"]["id"], api.MergeIn(), db=db, user=pm)
    return db, pm, p["id"]


def test_view_and_edit_config(project):
    db, pm, pid = project
    files = rv.review_files(pid, "ch:0001", db=db, user=pm)
    assert files["can_edit"] and len(files["files"]) == 1 and files["files"][0]["versions"][0]["received"]
    fid = files["files"][0]["latest"]
    view = rv.onlyoffice_config(fid, _req(), mode="view", db=db, user=pm)
    assert view["config"]["editorConfig"]["mode"] == "view" and not view["config"]["document"]["permissions"]["edit"]
    edit = rv.onlyoffice_config(fid, _req(), mode="edit", db=db, user=pm)
    cfg = edit["config"]
    assert cfg["editorConfig"]["mode"] == "edit" and cfg["editorConfig"]["customization"]["review"]["trackChanges"]
    assert cfg["editorConfig"]["plugins"]["pluginsData"] == ["http://localhost:8080/ec_oo_plugin/config.json"]
    assert "/api/v2/ec-tool/review/callback/" in cfg["editorConfig"]["callbackUrl"]
    # someone who can see the project but not change it gets View only
    other = _user(uid=2, name="pm2")
    assert rv.onlyoffice_config(fid, _req(), mode="edit", db=db, user=other)["config"]["editorConfig"]["mode"] == "view"


def test_save_makes_a_new_version_and_keeps_the_received_file(project, monkeypatch, tmp_path):
    db, pm, pid = project
    fid = rv.review_files(pid, "ch:0001", db=db, user=pm)["files"][0]["latest"]
    url = rv.onlyoffice_config(fid, _req(), mode="edit", db=db, user=pm)["config"]["editorConfig"]["callbackUrl"]
    token = url.split("t=")[1].replace("%3D", "=")
    edited = _chapter_bytes(tmp_path, 1, "Intro edited", "A heart, edited.")
    monkeypatch.setattr(rv, "_download", lambda u: edited)
    monkeypatch.setattr(rv, "_load_user", lambda db_, uid: pm if uid == pm.id else None)
    monkeypatch.setattr(rv, "verify_callback_token", lambda headers, body: body)  # OnlyOffice JWT checked elsewhere
    cb = lambda status, tok=token: asyncio.run(rv.onlyoffice_callback(fid, _req(body={"status": status, "url": "http://oo/x", "key": "k"}),
                                                                       t=tok, db=db))
    assert cb(1) == {"error": 0}  # editing: nothing stored
    assert cb(2, tok="bad") == {"error": 1}  # no valid token: refused
    assert cb(6) == {"error": 0}
    assert cb(2) == {"error": 0}  # same bytes again: no second version
    vs = rv.review_files(pid, "ch:0001", db=db, user=pm)["files"][0]["versions"]
    assert [v["version"] for v in vs] == [1, 2] and vs[1]["by"] == "PM1"
    v1, v2 = db.get(EcFile, vs[0]["id"]), db.get(EcFile, vs[1]["id"])
    assert v1.role == "input" and v1.state == "active" and v2.role == "edited" and v2.sha256 != v1.sha256
    # a view token cannot save
    view_tok = rv._token(fid, pm.id, False)
    assert cb(6, tok=view_tok) == {"error": 1}


def test_review_additions_survive_reread(project, monkeypatch, tmp_path):
    db, pm, pid = project
    rv.review_chapter(pid, "ch:0001", rv.ReviewIn(set={"author": "Sam Patel", "item2": 2, "item2_label": "Unnumbered tables"}), db=db, user=pm)
    rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_art={"kind": "Algorithm", "num": "1.1", "legend": "Chest pain"}), db=db, user=pm)
    out = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"type": "Figure", "num": "1.2", "credit": "Courtesy of Jane Roe."},
                                                       reviewed=True), db=db, user=pm)
    c = out["chapter"]
    assert c["author"] == "Sam Patel" and c["ev"]["H3"]["rule"].startswith("set in chapter review")
    assert any(a["kind"] == "Algorithm" and a["review"]["by"] == "PM1" for a in c["art"]) and c["reviewed"]
    with pytest.raises(HTTPException):
        rv.review_chapter(pid, "ch:0001", rv.ReviewIn(set={"sheet": "Ch 9"}), db=db, user=pm)  # not a review field
    with pytest.raises(HTTPException) as e:
        rv.review_chapter(pid, "ch:0001", rv.ReviewIn(reviewed=True), db=db, user=_user(uid=2, name="pm2"))
    assert e.value.status_code == 403

    # a saved version, then Re-read: the new reading comes in, the review values and rows stay
    src = db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "input").first()
    rv.store_version(db, src, _chapter_bytes(tmp_path, 1, "Intro v2", "A heart, edited."), pm)
    c2 = asyncio.run(rv.reread_chapter(pid, "ch:0001", db=db, user=pm))["chapter"]
    assert c2["title"] == "Intro v2" and c2["author"] == "Sam Patel" and c2["item2"] == 2
    assert any(a.get("kind") == "Algorithm" for a in c2["art"])
    assert any(p.get("src") == "Added in review" and p["num"] == "1.2" for p in c2["perms"]) and c2["reviewed"]


def test_edited_files_zip(project, tmp_path):
    db, pm, pid = project
    with pytest.raises(HTTPException):
        rv.edited_files_zip(pid, db=db, user=pm)  # nothing edited yet
    src = db.query(EcFile).filter(EcFile.project_id == pid, EcFile.role == "input").first()
    rv.store_version(db, src, b"PK-v2", pm)
    rv.store_version(db, src, b"PK-v3", pm)
    lst = rv.edited_files(pid, db=db, user=pm)["files"]
    assert [(f["name"], f["version"]) for f in lst] == [("Chapter 1.docx", 3)]
    resp = rv.edited_files_zip(pid, db=db, user=pm)
    data = b"".join(asyncio.run(_collect(resp)))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.namelist() == ["Chapter 1.docx"] and z.read("Chapter 1.docx") == b"PK-v3"  # latest version, received name
    assert json.loads(db.get(EcFile, lst[0]["file_id"]).note)["src"] == src.id


async def _collect(resp):
    out = []
    async for chunk in resp.body_iterator:
        out.append(chunk if isinstance(chunk, bytes) else chunk.encode())
    return out


def test_permission_number_with_the_word_figure(project):
    """'Figure 1.3' typed in the number box with a credit starting 'The …' is Figure 1.3, not 'Table Figure 1.3'."""
    db, pm, pid = project
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"type": "Figure", "num": "Figure 1.3",
                          "credit": "The second great osteopathic philosopher"}), db=db, user=pm)["chapter"]
    p = [x for x in c["perms"] if x.get("review")][-1]
    assert (p["type"], p["num"]) == ("Figure", "1.3")
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"type": "Figure", "num": "Table 1.2", "credit": "From X."}), db=db, user=pm)["chapter"]
    assert ([x for x in c["perms"] if x.get("review")][-1]["type"], [x for x in c["perms"] if x.get("review")][-1]["num"]) == ("Table", "1.2")
    with pytest.raises(HTTPException):
        rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"num": "Figure", "credit": "From X."}), db=db, user=pm)


def test_permission_replace_and_edit_split(project):
    """Figure 1.11 read with the credit inside the caption: Edit splits it; adding 1.11 again with replace changes that row."""
    from app.domains.post_prod.ec_tool import store
    from app.domains.post_prod.ec_tool.projects import carry_edits
    db, pm, pid = project
    st, c = rv._chapter(pid, "ch:0001")
    c["perms"] = [{"type": "Figure", "num": "1.11", "cap": "QRS complex waveforms. (From Selvester RH. 1985.)", "credit": "", "include": True}]
    store.save_state(pid, st)
    # Edit: the hand split is stored and survives a new reading of the same file
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(edit_perm={"idx": 0, "type": "Figure", "num": "1.11", "cap": "QRS complex waveforms.",
                                                                 "credit": "From Selvester RH. 1985."}), db=db, user=pm)["chapter"]
    assert (c["perms"][0]["cap"], c["perms"][0]["credit"]) == ("QRS complex waveforms.", "From Selvester RH. 1985.")
    fresh = {**c, "perms": [{"type": "Figure", "num": "1.11", "cap": "QRS complex waveforms. (From Selvester RH. 1985.)", "credit": "", "include": True}]}
    again, _ = carry_edits(c, fresh)
    assert again["perms"][0]["credit"] == "From Selvester RH. 1985." and len(again["perms"]) == 1
    with pytest.raises(HTTPException) as e:  # stale index
        rv.review_chapter(pid, "ch:0001", rv.ReviewIn(edit_perm={"idx": 0, "type": "Table", "num": "1.11", "credit": "x"}), db=db, user=pm)
    assert e.value.status_code == 409
    # Add with the same type and number: replace=True changes the row, no second Figure 1.11
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"type": "Figure", "num": "1.11", "cap": "QRS terms.",
                                                                "credit": "From Selvester RH, Wagner GS. 1985.", "replace": True}), db=db, user=pm)["chapter"]
    rows = [p for p in c["perms"] if p["num"] == "1.11"]
    assert len(rows) == 1 and rows[0]["cap"] == "QRS terms." and rows[0]["credit"].startswith("From Selvester RH, Wagner")
    # without replace: a second row ('Add as another row')
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm={"type": "Figure", "num": "1.11", "credit": "Courtesy of X."}), db=db, user=pm)["chapter"]
    assert len([p for p in c["perms"] if p["num"] == "1.11"]) == 2


def test_remove_a_read_row_and_the_workbench_cannot_overwrite_review(project):
    """Remove/undo on a row the tool read; an older workbench copy (lower rrev) does not overwrite review changes."""
    from app.domains.post_prod.ec_tool import store
    db, pm, pid = project
    st, c = rv._chapter(pid, "ch:0001")
    c["perms"] = [{"type": "Table", "num": "1.1", "cap": "Doses", "credit": "From X.", "include": True}]
    store.save_state(pid, st)
    stale = api.get_state(pid, db=db, user=pm)["chapters"]  # the workbench loads the project
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(include_perm={"idx": 0, "type": "Table", "num": "1.1", "include": False}), db=db, user=pm)["chapter"]
    assert c["perms"][0]["include"] is False and c["rrev"] >= 1
    r = api.put_state(pid, api.StateIn(chapters=stale), db=db, user=pm)  # its auto-save, from before the review change
    assert r["kept_review"] == ["ch:0001"]
    assert api.get_state(pid, db=db, user=pm)["chapters"][0]["perms"][0]["include"] is False
    fresh = api.get_state(pid, db=db, user=pm)["chapters"]  # a current copy saves normally
    fresh[0]["title"] = "Intro (edited)"
    assert api.put_state(pid, api.StateIn(chapters=fresh), db=db, user=pm)["kept_review"] == []
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(include_perm={"idx": 0, "type": "Table", "num": "1.1", "include": True}), db=db, user=pm)["chapter"]
    assert c["perms"][0]["include"] is True and c["title"] == "Intro (edited)"


def test_state_saves_never_interleave(tmp_path, monkeypatch):
    """Two requests saving one project at once (auto-save + review change) once mixed their bytes in a shared temp
    file (p18: 'Not a gzipped file'). Each save now has its own temp file, and read-change-save holds the project lock."""
    import threading
    from app.domains.post_prod.ec_tool import store
    monkeypatch.setenv("EC_TOOL_STORE", str(tmp_path))
    store.save_state(5, {"chapters": [], "n": 0, "pad": "x" * 200_000})
    def worker():
        for _ in range(15):
            with store.state_lock(5):
                st = store.load_state(5)
                st["n"] += 1
                store.save_state(5, st)  # re-entrant inside the lock
    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert store.load_state(5)["n"] == 90  # no lost update, the file always reads
    assert not list((tmp_path / "p5").glob("*.tmp")) and not list((tmp_path / "p5").glob(".*.tmp"))


def test_missing_template_is_a_clear_503(monkeypatch, tmp_path):
    """Testing server 31-Dec-2026: *.xlsx is git-ignored, the bundled template was not deployed — a clear 503, not a crash."""
    from pathlib import Path
    from app.domains.post_prod.ec_tool import router as r
    monkeypatch.setattr(r, "TEMPLATE_PATH", Path(tmp_path) / "missing.xlsx")
    r._HEADER_CACHE.clear()
    with pytest.raises(HTTPException) as e:
        asyncio.run(r.header_preview(user=None))
    assert e.value.status_code == 503 and "EC_TOOL_TEMPLATE" in e.value.detail


def test_anything_missed_can_be_added_in_review(project):
    """1-Jan-2027: every kind the manual log has can be logged by hand — three-level numbers, unnumbered and visual abstracts."""
    db, pm, pid = project
    add = lambda **x: rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_perm=x), db=db, user=pm)["chapter"]
    c = add(type="Table", num="2.2-1", credit="Thompson A. 2024 Guideline.")
    c = add(type="Figure", num="Figure 1.1.1", credit="From X.")
    c = add(type="UnFig", num="", credit="fizkes/Shutterstock")
    c = add(type="UnFig", num="", credit="Boonkung/Shutterstock")
    c = add(type="Visual abstract", num="1.4", credit="Kouz K, et al. 2021.")
    c = add(type="Unnumbered table", num="", credit="Nussbaum A. Pocket Guide. 2014.")
    c = add(type="Other", num="Case study photo", credit="Getty Images")
    got = [(p["type"], p["num"]) for p in c["perms"] if p.get("review")]
    assert got == [("Table", "2.2-1"), ("Figure", "1.1.1"), ("Figure", "UnFig 1.1"), ("Figure", "UnFig 1.2"),
                   ("Figure", "Visual abstract 1.4"), ("Table", "Unnum table 1.1"), ("Other feature", "Case study photo")]
    with pytest.raises(HTTPException):
        add(type="Figure", num="", credit="From X.")  # a numbered kind needs its number
    # art: an unnumbered figure with no number takes the next one; a visual abstract row
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_art={"kind": "UnFig", "num": ""}), db=db, user=pm)["chapter"]
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(add_art={"kind": "Visual abstract", "num": "1.4"}), db=db, user=pm)["chapter"]
    assert [(a["kind"], a["num"]) for a in c["art"] if a.get("review")] == [("UnFig", "1.1"), ("Visual abstract", "1.4")]


def test_remove_an_art_row_the_tool_read(project):
    """An art row the tool read wrongly is taken out (not written), brought back with undo, and stays out after a re-read."""
    from app.domains.post_prod.ec_tool import store
    from app.domains.post_prod.ec_tool.projects import carry_edits
    db, pm, pid = project
    st, c = rv._chapter(pid, "ch:0001")
    c["art"] = [{"kind": "Figure", "num": "1.1", "label": "1.1"}, {"kind": "Figure", "num": "28.32", "label": "28.32"}]
    store.save_state(pid, st)
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(remove_art={"kind": "Figure", "label": "28.32", "remove": True}), db=db, user=pm)["chapter"]
    assert [a["label"] for a in c["art"]] == ["1.1"] and c["art_removed"][0]["label"] == "28.32"
    again, _ = carry_edits(c, {**c, "art": [{"kind": "Figure", "num": "1.1", "label": "1.1"}, {"kind": "Figure", "num": "28.32", "label": "28.32"}],
                               "art_removed": []})
    assert [a["label"] for a in again["art"]] == ["1.1"] and [a["label"] for a in again["art_removed"]] == ["28.32"]
    c = rv.review_chapter(pid, "ch:0001", rv.ReviewIn(remove_art={"kind": "Figure", "label": "28.32", "remove": False}), db=db, user=pm)["chapter"]
    assert sorted(a["label"] for a in c["art"]) == ["1.1", "28.32"] and not c["art_removed"]
    with pytest.raises(HTTPException) as e:
        rv.review_chapter(pid, "ch:0001", rv.ReviewIn(remove_art={"kind": "Figure", "label": "9.9"}), db=db, user=pm)
    assert e.value.status_code == 409

"""Word round-trip: comments, replies, tracked changes, moves, formatting changes, equations
and images survive every review-page save, and new items carry the stage name (S4c_TE …).

The fixture is a real .docx: python-docx builds the body, then raw XML adds what it
cannot (a reply in commentsExtended.xml, w:ins/w:del, a move, w:rPrChange, OMML).
"""
from __future__ import annotations

import io
import re
import shutil
import uuid
import zipfile
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W, "w14": W14, "w15": W15, "m": M}

OMML = (f'<m:oMath xmlns:m="{M}"><m:r><m:t>CL</m:t></m:r><m:r><m:t>=</m:t></m:r>'
        f'<m:r><m:t>k</m:t></m:r></m:oMath>')


def _png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 90, 200)).save(buf, "PNG")
    return buf.getvalue()


def build_fixture(path: Path) -> Path:
    doc = Document()
    p1 = doc.add_paragraph("Children receive ")
    dose = p1.add_run("15 mg/kg")
    p1.add_run(" every 6 hours.")
    doc.add_comment([dose], text="Please check this dose.", author="Dr. Smith", initials="DS")
    p2 = doc.add_paragraph("Dosing in children")
    doc.add_comment([p2.runs[0]], text="Heading level?", author="Dr. Smith", initials="DS")
    doc.add_paragraph("Rates were approximately similar.")       # tracked del/ins added below
    doc.add_paragraph("Moved text sits here. Target:")          # move
    doc.add_paragraph("Formatted run here.")                     # rPrChange
    doc.add_paragraph("Clearance is ")                           # inline OMML
    doc.add_paragraph("Item with math ", style="List Bullet")     # OMML in a list item
    pic = doc.add_paragraph()
    img = Path(path).with_suffix(".png")
    img.write_bytes(_png())
    pic.add_run().add_picture(str(img))
    doc.save(path)

    # --- raw XML additions ---------------------------------------------------
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    body = etree.fromstring(parts["word/document.xml"])
    paras = body.findall(".//w:body/w:p", NS)

    def w(tag):
        return f"{{{W}}}{tag}"

    # reply (w:id 2) on the first comment's range
    p0 = paras[0]
    start = p0.find("w:commentRangeStart", NS)
    end = p0.find("w:commentRangeEnd", NS)
    rs = etree.Element(w("commentRangeStart")); rs.set(w("id"), "2")
    start.addnext(rs)
    re_ = etree.Element(w("commentRangeEnd")); re_.set(w("id"), "2")
    end.addnext(re_)
    ref_run = etree.SubElement(p0, w("r"))
    ref = etree.SubElement(ref_run, w("commentReference")); ref.set(w("id"), "2")

    # tracked deletion + insertion by the author
    p_tc = paras[2]
    r_old = p_tc.find("w:r", NS)
    r_old.find("w:t", NS).text = "Rates were "
    d = etree.SubElement(p_tc, w("del"), {w("id"): "901", w("author"): "Dr. Smith", w("date"): "2026-11-20T00:00:00Z"})
    dr = etree.SubElement(d, w("r")); dt = etree.SubElement(dr, w("delText")); dt.text = "approximately"
    i = etree.SubElement(p_tc, w("ins"), {w("id"): "902", w("author"): "Dr. Smith", w("date"): "2026-11-20T00:00:00Z"})
    ir = etree.SubElement(i, w("r")); it = etree.SubElement(ir, w("t")); it.text = "about"
    tail = etree.SubElement(p_tc, w("r")); tt = etree.SubElement(tail, w("t")); tt.text = " similar."
    tt.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

    # move
    p_mv = paras[3]
    attrs = {w("author"): "Dr. Smith", w("date"): "2026-11-21T00:00:00Z"}
    etree.SubElement(p_mv, w("moveFromRangeStart"), {w("id"): "910", w("name"): "move1", **attrs})
    mf = etree.SubElement(p_mv, w("moveFrom"), {w("id"): "911", **attrs})
    mr = etree.SubElement(mf, w("r")); mt = etree.SubElement(mr, w("t")); mt.text = " old place"
    etree.SubElement(p_mv, w("moveFromRangeEnd"), {w("id"): "910"})
    etree.SubElement(p_mv, w("moveToRangeStart"), {w("id"): "912", w("name"): "move1", **attrs})
    mto = etree.SubElement(p_mv, w("moveTo"), {w("id"): "913", **attrs})
    mr2 = etree.SubElement(mto, w("r")); mt2 = etree.SubElement(mr2, w("t")); mt2.text = " new place"
    etree.SubElement(p_mv, w("moveToRangeEnd"), {w("id"): "912"})

    # rPrChange: run is bold now, was plain
    r_fmt = paras[4].find("w:r", NS)
    rpr = r_fmt.find("w:rPr", NS)
    if rpr is None:
        rpr = etree.Element(w("rPr")); r_fmt.insert(0, rpr)
    etree.SubElement(rpr, w("b"))
    chg = etree.SubElement(rpr, w("rPrChange"), {w("id"): "920", w("author"): "Dr. Smith", w("date"): "2026-11-22T00:00:00Z"})
    etree.SubElement(chg, w("rPr"))

    # OMML inline + in list item
    paras[5].append(etree.fromstring(OMML))
    paras[6].append(etree.fromstring(OMML))
    parts["word/document.xml"] = etree.tostring(body, xml_declaration=True, encoding="UTF-8", standalone=True)

    # comments.xml: reply body + paraIds; commentsExtended with parent + done
    croot = etree.fromstring(parts["word/comments.xml"])
    comments = croot.findall("w:comment", NS)
    for n, c in enumerate(comments):
        for p in c.findall("w:p", NS):
            p.set(f"{{{W14}}}paraId", f"1000000{n}")
    reply = etree.SubElement(croot, w("comment"), {w("id"): "2", w("author"): "S4c_Reference", w("initials"): "REF",
                                                  w("date"): "2026-11-28T00:00:00Z"})
    rp = etree.SubElement(reply, w("p")); rp.set(f"{{{W14}}}paraId", "10000009")
    rr = etree.SubElement(rp, w("r")); rt = etree.SubElement(rr, w("t")); rt.text = "Dose matches ref 12."
    parts["word/comments.xml"] = etree.tostring(croot, xml_declaration=True, encoding="UTF-8", standalone=True)
    ext = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w15:commentsEx xmlns:w15="{W15}">'
           f'<w15:commentEx w15:paraId="10000000" w15:done="0"/>'
           f'<w15:commentEx w15:paraId="10000001" w15:done="1"/>'
           f'<w15:commentEx w15:paraId="10000009" w15:paraIdParent="10000000" w15:done="0"/>'
           f'</w15:commentsEx>').encode()
    parts["word/commentsExtended.xml"] = ext
    ct = etree.fromstring(parts["[Content_Types].xml"])
    o = etree.SubElement(ct, "{http://schemas.openxmlformats.org/package/2006/content-types}Override")
    o.set("PartName", "/word/commentsExtended.xml")
    o.set("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml")
    parts["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone=True)
    rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
    rel = etree.SubElement(rels, "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship")
    rel.set("Id", "rId900")
    rel.set("Type", "http://schemas.microsoft.com/office/2011/relationships/commentsExtended")
    rel.set("Target", "commentsExtended.xml")
    parts["word/_rels/document.xml.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)
    return path


# ---------------------------------------------------------------------------
def _xml(path, part="word/document.xml"):
    with zipfile.ZipFile(path) as z:
        return etree.fromstring(z.read(part)) if part in z.namelist() else None


def _comments(path):
    root = _xml(path, "word/comments.xml")
    from app.processing.word_comments import read_word_comments
    by = {c.wid: c for c in read_word_comments(str(path))}
    return root, by


@pytest.fixture()
def roundtrip_file(db_session, file_record_factory):
    record, _ = file_record_factory(filename="roundtrip.docx")
    processed = Path(record.path).with_name("roundtrip_Processed.docx")
    build_fixture(processed)
    return record, processed


def _load(db, file_id):
    from app.domains.review import service
    import logging
    return service.get_file_xhtml_runs(db, file_id=file_id, logger=logging.getLogger("t"))["content"]


def _save(db, file_id, html, stage="te"):
    from app.domains.review import service
    from app.core.review_stages import stage_author
    import logging
    return service.save_xhtml_delta_and_convert(db, file_id=file_id, html_content=html,
                                                username=stage_author(stage), logger=logging.getLogger("t"))


# ---------------------------------------------------------------------------
def test_import_anchors_comments_and_keeps_changes(db_session, roundtrip_file):
    from app import models
    record, _ = roundtrip_file
    html = _load(db_session, record.id)
    assert "data-word-comment-" not in html
    rows = {r.word_comment_id: r for r in db_session.query(models.Comment).filter_by(file_id=record.id)}
    assert set(rows) == {0, 1, 2}
    assert rows[0].author_name == "Dr. Smith" and rows[0].origin == "word"
    assert rows[1].resolved is True
    assert rows[2].parent_uuid == rows[0].comment_uuid          # reply
    assert f'data-comment-id="{rows[0].comment_uuid}"' in html
    assert f'data-comment-id="{rows[2].comment_uuid}"' not in html   # replies hang under the parent
    # the comment covers exactly "15 mg/kg"
    m = re.search(rf'data-comment-id="{rows[0].comment_uuid}"[^>]*>(.*?)</span>', html)
    assert m and "15 mg/kg" in m.group(1) and "Children" not in m.group(1)
    assert 'data-change-id="w901"' in html and 'data-change-id="w902"' in html
    assert 'data-move="from"' in html and 'data-move="to"' in html
    assert 'class="tc-format"' in html
    assert html.count("math-node") >= 2                            # body + list item


@pytest.mark.parametrize("stages", [("tagging", "reference", "te", "le")])
def test_saves_without_edits_keep_everything(db_session, roundtrip_file, stages):
    record, processed = roundtrip_file
    before_comments = _comments(processed)[1]
    for stage in stages:
        _save(db_session, record.id, _load(db_session, record.id), stage)
    root, after = _comments(processed)
    assert {k: (v.author, v.text, v.parent_wid, v.done) for k, v in after.items()} == \
           {k: (v.author, v.text, v.parent_wid, v.done) for k, v in before_comments.items()}
    doc = _xml(processed)
    for wid in ("0", "1", "2"):
        assert len(doc.findall(f".//w:commentRangeStart[@w:id='{wid}']", NS)) == 1
        assert len(doc.findall(f".//w:commentReference[@w:id='{wid}']", NS)) == 1
    dels = doc.findall(".//w:del", NS)
    ins = doc.findall(".//w:ins", NS)
    assert any(d.get(f"{{{W}}}author") == "Dr. Smith" and "approximately" in "".join(d.itertext()) for d in dels)
    assert any(i.get(f"{{{W}}}author") == "Dr. Smith" and "about" in "".join(i.itertext()) for i in ins)
    assert doc.findall(".//w:moveFrom", NS) and doc.findall(".//w:moveTo", NS)
    assert doc.findall(".//w:moveFromRangeStart", NS)
    assert doc.findall(".//w:rPrChange", NS)
    assert len(doc.findall(".//m:oMath", NS)) == 2
    assert doc.findall(".//w:drawing", NS)


def test_page_comment_reply_delete_and_tracked_edit(db_session, roundtrip_file):
    from app import models
    from app.core.review_stages import stage_author
    record, processed = roundtrip_file
    html = _load(db_session, record.id)
    rows = {r.word_comment_id: r for r in db_session.query(models.Comment).filter_by(file_id=record.id)}

    # a comment added on the Technical page, a reply to the author's comment, delete the resolved one
    new_uuid = str(uuid.uuid4())
    db_session.add(models.Comment(file_id=record.id, comment_uuid=new_uuid, text="Spell out mg/kg?",
                                  author_name=stage_author("te"), stage="te", origin="page:te"))
    reply_uuid = str(uuid.uuid4())
    db_session.add(models.Comment(file_id=record.id, comment_uuid=reply_uuid, text="Agreed.",
                                  author_name=stage_author("le"), stage="le", origin="page:le",
                                  parent_uuid=rows[0].comment_uuid))
    from datetime import datetime, timezone
    rows[1].deleted_at = datetime.now(timezone.utc)
    db_session.commit()

    html = html.replace("Rates were ", f'<span class="tc-comment" data-comment-id="{new_uuid}">Rates were </span>', 1)
    html = html.replace("Formatted run here.", 'Formatted run here.<ins class="tc-insert">NEW</ins>', 1)
    _save(db_session, record.id, html, "te")

    _root, after = _comments(processed)
    by_text = {c.text: c for c in after.values()}
    assert by_text["Spell out mg/kg?"].author == "S4c_TE"
    assert by_text["Agreed."].author == "S4c_LE"
    assert by_text["Agreed."].parent_wid == by_text["Please check this dose."].wid
    assert by_text["Dose matches ref 12."].parent_wid == by_text["Please check this dose."].wid
    assert "Heading level?" not in by_text                         # deleted: gone from the file
    doc = _xml(processed)
    deleted_wid = str(rows[1].word_comment_id)
    assert not doc.findall(f".//w:commentRangeStart[@w:id='{deleted_wid}']", NS)
    new_ins = [i for i in doc.findall(".//w:ins", NS) if "NEW" in "".join(i.itertext())]
    assert new_ins and new_ins[0].get(f"{{{W}}}author") == "S4c_TE"
    people = _xml(processed, "word/people.xml")
    authors = {p.get(f"{{{W15}}}author") for p in people.iter(f"{{{W15}}}person")}
    assert {"S4c_TE", "S4c_LE", "Dr. Smith"} <= authors

    # the next load keeps the same uuids (no duplicates from the re-import)
    _load(db_session, record.id)
    assert db_session.query(models.Comment).filter_by(file_id=record.id).count() == 5


def test_export_keeps_one_copy_and_purges_deleted(db_session, roundtrip_file):
    from app import models
    from app.domains.review import service
    import logging
    record, processed = roundtrip_file
    _save(db_session, record.id, _load(db_session, record.id), "te")
    row = db_session.query(models.Comment).filter_by(file_id=record.id, word_comment_id=1).one()
    from datetime import datetime, timezone
    row.deleted_at = datetime.now(timezone.utc)   # deleted after the last save
    db_session.commit()
    out = service.get_export_payload(db_session, file_id=record.id, logger=logging.getLogger("t"))
    _root, comments = _comments(out["path"])
    texts = [c.text for c in comments.values()]
    assert texts.count("Please check this dose.") == 1
    assert "Heading level?" not in texts


def test_resolve_changes_by_author(db_session, roundtrip_file):
    from app.domains.review import service
    record, processed = roundtrip_file
    res = service.resolve_tracked_changes(db_session, file_id=record.id, action="accept", authors=["Dr. Smith"])
    assert res["count"] >= 4
    doc = _xml(processed)
    text = "".join(doc.itertext())
    assert "about" in text and "approximately" not in text
    assert not doc.findall(".//w:del", NS) and not doc.findall(".//w:moveFrom", NS)
    assert not doc.findall(".//w:rPrChange", NS)


def test_reject_restores_deleted_text():
    from app.processing.tracked_changes_resolve import resolve_in_root
    p = etree.fromstring(
        f'<w:p xmlns:w="{W}"><w:del w:id="1" w:author="A"><w:r><w:delText>old</w:delText></w:r></w:del>'
        f'<w:ins w:id="2" w:author="A"><w:r><w:t>new</w:t></w:r></w:ins></w:p>')
    assert resolve_in_root(p, "reject", authors=["A"]) == 2
    assert "".join(p.itertext()) == "old"
    assert p.find(".//w:t", NS) is not None


def test_cross_reference_pass_keeps_images_and_comment_anchors(tmp_path):
    import re as _re
    from app.utils.utils.structuring_lib.styler import _split_cross_reference_runs
    path = build_fixture(tmp_path / "x.docx")
    doc = Document(path)
    p0 = doc.paragraphs[0]
    p0.add_run(" See Figure 2.")
    pic_para = doc.paragraphs[-1]
    pic_para.add_run(" (Figure 3)")
    doc.styles.add_style("FigureCitation", 2)
    for p in (p0, pic_para):
        _split_cross_reference_runs(p, _re.compile(r"Figure \d+"), "FigureCitation")
    assert p0._p.findall(".//w:commentRangeStart", NS) and p0._p.findall(".//w:commentReference", NS)
    assert pic_para._p.findall(".//w:drawing", NS)
    styled = [r for r in p0._p.findall("w:r", NS)
              if r.find("w:rPr/w:rStyle[@w:val='FigureCitation']", NS) is not None]
    assert ["".join(t.text or "" for t in r.findall("w:t", NS)) for r in styled] == ["Figure 2"]

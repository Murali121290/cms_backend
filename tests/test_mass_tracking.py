"""Mass tracking: one save marking the whole text as one person's insertion (accidental Ctrl+Z).

The save guard refuses such a write; the repair takes text the older version already
had out of the insertion again and keeps the real corrections tracked.
"""

import shutil
import zipfile

import pytest
from docx import Document
from lxml import etree

from app.processing.mass_tracking import (
    MassTrackingWriteError,
    insert_shares,
    unwrap_existing_insertions,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DATE = "2026-01-01T00:00:00Z"


def _rewrite(path, fn):
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    root = etree.fromstring(parts["word/document.xml"])
    fn(root.find(W + "body"))
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)


def _ins(author, i):
    el = etree.Element(W + "ins")
    el.set(W + "id", str(9000 + i))
    el.set(W + "author", author)
    el.set(W + "date", DATE)
    return el


def _chapter(tmp_path):
    """30 paragraphs (~3000 chars); paragraph 3 ends with an S4c_TE insertion."""
    path = str(tmp_path / "ref.docx")
    doc = Document()
    for i in range(30):
        doc.add_paragraph(f"Paragraph {i:02d} discusses the assessment of the patient and the findings in detail here.")
    doc.paragraphs[3].add_run(" TE added this.")
    doc.save(path)

    def te(body):
        p = [p for p in body if p.tag == W + "p"][3]
        run = p.findall(W + "r")[-1]
        box = _ins("S4c_TE", 1)
        run.addprevious(box)
        box.append(run)
    _rewrite(path, te)
    return path


def _mass_track(ref, out, author="S4c_Ramya"):
    """What the accident produced: every run inside one author's insertion, plus two real corrections."""
    shutil.copy(ref, out)

    def fn(body):
        paras = [p for p in body if p.tag == W + "p"]
        # real corrections: words added to paragraph 5, a new paragraph after 10
        r = etree.SubElement(paras[5], W + "r")
        etree.SubElement(r, W + "t").text = " REAL NEW WORDS"
        new_p = etree.Element(W + "p")
        etree.SubElement(etree.SubElement(new_p, W + "r"), W + "t").text = "A brand new paragraph added by the editor."
        paras[10].addnext(new_p)
        # the accident: earlier insertions dissolved, everything wrapped in the author's insertion
        for old in list(body.iter(W + "ins")):
            parent = old.getparent()
            i = parent.index(old)
            for c in list(old):
                parent.insert(i, c)
                i += 1
            parent.remove(old)
        for n, run in enumerate(list(body.iter(W + "r"))):
            box = _ins(author, 100 + n)
            run.addprevious(box)
            box.append(run)
    _rewrite(out, fn)


def _pieces(path):
    """[(paragraph text, [(author or None, text)])] - who holds which text."""
    body = etree.fromstring(zipfile.ZipFile(path).read("word/document.xml")).find(W + "body")
    out = []
    for p in body.iter(W + "p"):
        segs = []
        for t in p.iter(W + "t"):
            ins = next((a for a in t.iterancestors() if a.tag == W + "ins"), None)
            who = ins.get(W + "author") if ins is not None else None
            if segs and segs[-1][0] == who:
                segs[-1] = (who, segs[-1][1] + (t.text or ""))
            else:
                segs.append((who, t.text or ""))
        out.append(("".join(s for _, s in segs), segs))
    return out


def test_insert_shares_measures_each_author(tmp_path):
    ref = _chapter(tmp_path)
    total, shares = insert_shares(ref)
    assert total > 2000
    assert 0 < shares["S4c_TE"] < 0.01
    hit = str(tmp_path / "hit.docx")
    _mass_track(ref, hit)
    assert insert_shares(hit)[1]["S4c_Ramya"] == pytest.approx(1.0)


def test_repair_untracks_existing_text_and_keeps_real_corrections(tmp_path):
    ref = _chapter(tmp_path)
    hit = str(tmp_path / "hit.docx")
    _mass_track(ref, hit)
    out = str(tmp_path / "fixed.docx")
    res = unwrap_existing_insertions(hit, ref, out)

    assert res.written and res.author == "S4c_Ramya"
    assert res.share_after < 0.05
    pieces = _pieces(out)
    # text is unchanged
    assert [t for t, _ in pieces] == [t for t, _ in _pieces(hit)]
    by_text = {t: segs for t, segs in pieces}
    plain = next(segs for t, segs in pieces if t.startswith("Paragraph 00"))
    assert plain == [(None, plain[0][1])]
    # the real corrections are still the author's insertions
    p5 = next(segs for t, segs in pieces if t.startswith("Paragraph 05"))
    assert p5[-1] == ("S4c_Ramya", " REAL NEW WORDS") and p5[0][0] is None
    assert by_text["A brand new paragraph added by the editor."] == [
        ("S4c_Ramya", "A brand new paragraph added by the editor.")]
    # the earlier TE insertion goes back to S4c_TE
    p3 = next(segs for t, segs in pieces if t.startswith("Paragraph 03"))
    assert p3[-1] == ("S4c_TE", " TE added this.")
    Document(out)  # opens


def test_repair_ids_are_unique(tmp_path):
    ref = _chapter(tmp_path)
    hit = str(tmp_path / "hit.docx")
    _mass_track(ref, hit)
    out = str(tmp_path / "fixed.docx")
    unwrap_existing_insertions(hit, ref, out)
    body = etree.fromstring(zipfile.ZipFile(out).read("word/document.xml"))
    ids = [e.get(W + "id") for e in body.iter(W + "ins", W + "del")]
    assert len(ids) == len(set(ids))


def test_save_guard_refuses_mass_tracking_and_keeps_the_old_docx(tmp_path):
    from app.processing.docx_duplicate_repair import guarded_convert

    ref = _chapter(tmp_path)
    work = str(tmp_path / "work.docx")
    shutil.copy(ref, work)
    before = open(work, "rb").read()
    html = str(tmp_path / "none.html")
    open(html, "w").write("<html><body></body></html>")

    with pytest.raises(MassTrackingWriteError) as e:
        guarded_convert(lambda: _mass_track(ref, work), work, html)
    assert e.value.author == "S4c_Ramya" and e.value.after > 0.8
    assert open(work, "rb").read() == before


def test_save_guard_lets_ordinary_tracked_corrections_through(tmp_path):
    from app.processing.docx_duplicate_repair import guarded_convert

    ref = _chapter(tmp_path)
    work = str(tmp_path / "work.docx")
    shutil.copy(ref, work)
    html = str(tmp_path / "none.html")
    open(html, "w").write("<html><body></body></html>")

    def edit():
        def fn(body):
            p = [p for p in body if p.tag == W + "p"][7]
            box = etree.SubElement(p, W + "ins")
            box.set(W + "id", "77")
            box.set(W + "author", "S4c_Ramya")
            etree.SubElement(etree.SubElement(box, W + "r"), W + "t").text = " a correction"
        _rewrite(work, fn)

    guarded_convert(edit, work, html)  # no exception
    assert "a correction" in "".join(t for t, _ in _pieces(work))

/* PDF.js <-> TinyMCE paragraph sync for d2id books. Add this once to the page; no other code changes:

     <script src="/d2id/pdf-xhtml-sync.js" data-url="/d2id/revisions/{rev}.json"></script>

   {rev} is replaced by the data-rev of the XHTML open in the editor, which is the "id" of its revision.json.
   Needs: PDF.js shown as HTML pages from the same domain (not the browser's built-in PDF viewer). */
(function () {
  'use strict';
  const urlTemplate = document.currentScript.dataset.url;
  let book = null, wanted = null, selected = null;
  const wired = new WeakSet();

  // The page and every iframe in it that this script may read (TinyMCE and PDF.js are both in iframes,
  // including iframes hosted inside open Shadow DOMs such as <pdfjs-viewer-element>).
  function documents() {
    const found = [document];
    const scanRoot = root => {
      for (const frame of root.querySelectorAll('iframe')) {
        try { if (frame.contentDocument?.body) found.push(frame.contentDocument); } catch (e) { /* other domain */ }
      }
      for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot) scanRoot(el.shadowRoot);
      }
    };
    for (let i = 0; i < found.length; i++) scanRoot(found[i]);
    return found;
  }
  const editorDoc = () => documents().find(d =>
    (d.body.classList.contains('mce-content-body') || d.body.isContentEditable) && d.querySelector('[data-paragraph]'));
  const pdfPages = () => documents().flatMap(d => [...d.querySelectorAll('.page[data-page-number]')]);
  const sizeOf = page => book.pages[Number(page.dataset.pageNumber) - 1];   // physical page, not the printed folio

  function load(rev) {
    if (rev === wanted) return;
    wanted = rev; book = null; selected = null;
    fetch(urlTemplate.replace('{rev}', rev), {cache: 'no-store'})
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(json => {
        if (json.id !== rev) throw new Error('that file is revision ' + json.id);
        if (wanted === rev) book = json;
      })
      .catch(e => console.warn(`PDF sync: no positions for revision ${rev}: ${e.message}`));
  }

  // Highlights are never written into the text: the editor gets a style rule in its <head> (not saved), the PDF
  // gets boxes that let the mouse through.
  function paint() {
    const editor = editorDoc();
    if (editor) {
      let style = editor.getElementById('d2id-sync');
      if (!style) {
        style = editor.createElement('style');
        style.id = 'd2id-sync';
        editor.head.append(style);
      }
      const rule = selected ? `[data-paragraph="${selected.replace(/["\\]/g, '\\$&')}"]` +
        '{outline:2px solid #27795e;background:#35b58424}' : '';
      if (style.textContent !== rule) style.textContent = rule;
    }
    if (!book) return;
    const paragraph = book.paragraphs.find(p => p.id === selected);
    for (const page of pdfPages()) {
      const size = sizeOf(page), number = Number(page.dataset.pageNumber) - 1;
      const regions = paragraph && size ? paragraph.regions.filter(r => r.page === number) : [];
      const old = [...page.querySelectorAll('.d2id-hit')];
      if (old.length === regions.length && old.every(box => box.dataset.id === selected)) continue;
      old.forEach(box => box.remove());
      for (const r of regions) {
        const box = page.ownerDocument.createElement('div');
        box.className = 'd2id-hit';
        box.dataset.id = selected;
        box.style.cssText = 'position:absolute;pointer-events:none;z-index:10;background:rgba(53,181,132,.35);' +
          `left:${r.x / size.width * 100}%;top:${r.y / size.height * 100}%;` +
          `width:${r.width / size.width * 100}%;height:${r.height / size.height * 100}%`;
        page.append(box);
      }
    }
  }

  function clickedInEditor(event) {
    const paragraph = event.target.closest?.('[data-paragraph]');
    if (!paragraph || !book) return;
    selected = paragraph.getAttribute('data-paragraph');
    paint();
    const boxes = pdfPages().flatMap(page => [...page.querySelectorAll('.d2id-hit')]);
    const visible = box => {
      const r = box.getBoundingClientRect();
      return r.top >= 0 && r.bottom <= box.ownerDocument.defaultView.innerHeight;
    };
    if (boxes.length && !boxes.some(visible)) boxes[0].scrollIntoView({block: 'center'});
  }

  function clickedOnPdf(event) {
    const page = event.target.closest?.('.page[data-page-number]');
    if (!page || !book || !sizeOf(page) || String(page.ownerDocument.getSelection())) return;
    const size = sizeOf(page), number = Number(page.dataset.pageNumber) - 1, rect = page.getBoundingClientRect();
    const x = (event.clientX - rect.left - page.clientLeft) / page.clientWidth * size.width;
    const y = (event.clientY - rect.top - page.clientTop) / page.clientHeight * size.height;
    let best = null, area = Infinity;               // the smallest line under the mouse (table cells overlap)
    for (const p of book.paragraphs) {
      for (const r of p.regions) {
        if (r.page === number && x >= r.x && x <= r.x + r.width && y >= r.y && y <= r.y + r.height &&
            r.width * r.height < area) { best = p; area = r.width * r.height; }
      }
    }
    if (!best) return;
    selected = best.id;
    paint();
    const editor = editorDoc();
    [...(editor?.querySelectorAll('[data-paragraph]') || [])]
      .find(n => n.getAttribute('data-paragraph') === selected)?.scrollIntoView({block: 'center'});
  }

  // The editor and the viewer are created (and re-created) by the application at any time.
  setInterval(() => {
    for (const d of documents()) {
      if (wired.has(d)) continue;
      wired.add(d);
      d.addEventListener('click', e => { clickedOnPdf(e); if (d === editorDoc()) clickedInEditor(e); }, true);
    }
    const first = editorDoc()?.querySelector('[data-paragraph][data-rev]');
    if (first) load(first.getAttribute('data-rev'));
    paint();
  }, 500);
})();

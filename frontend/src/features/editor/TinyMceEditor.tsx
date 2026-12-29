import { useState, useEffect, useRef, useImperativeHandle, forwardRef } from "react";
import { Editor } from "@tinymce/tinymce-react";
import { Save, Loader2, CheckCircle2, MessageSquare, Check, X, CheckCheck, XCircle, FileText, PanelRightClose, PanelRightOpen } from "lucide-react";
import { TC_AUTHOR_CSS, authorColorKey } from "./authorColors";
import { Button } from "@/components/ui/Button";

export interface TinyMceEditorProps {
  initialContent: string;
  onSave: (html: string) => Promise<void>;
  isSaving?: boolean;
  saveLabel?: string;
  documentTitle?: string;
  height?: string;
  trackChangesEnabled?: boolean;
  onTrackChangesToggle?: (v: boolean) => void;
  onContentChange?: () => void;
  styles?: string[];
  currentUser?: string;
  fileId?: string;
  onAddStyle?: (newStyle: string) => void;
  onSelectionUpdate?: (props: { editor: any }) => void;
  customCss?: string;
  /** Preserve original <?xml?>, <html> attrs, and <head> (<style>, <link>, <meta>) when saving/serializing. Defaults to true. */
  preserveDocumentEnvelope?: boolean;
  leftViewMode?: 'pdf' | 'xml';
  onToggleLeftViewMode?: () => void;
  onShowUpdatedXml?: () => void;
  onShowPdfProof?: () => void;
  isConvertingXml?: boolean;
  /** View only (someone else holds the file lock): the editor is disabled and Save does nothing. */
  readOnly?: boolean;
}

export interface TinyMceEditorHandle {
  editor: {
    getHTML: () => string;
  };
  triggerCommentDialog: () => void;
}

export interface CommentReply {
  id: string;
  author: string;
  date: string;
  text: string;
}

export interface CommentItem {
  id: string;
  author: string;
  date: string;
  text: string;
  selectedText: string;
  isResolved?: boolean;
  replies?: CommentReply[];
}

const STRUCTURAL_BLOCK_XML_TAGS = new Set([
  "book-body",
  "book-part",
  "book-part-meta",
  "body",
  "disp-quote",
  "sec",
  "title-group",
  "contrib-group",
  "abstract",
  "kwd-group",
  "table-wrap",
  "fig",
  "caption",
  "app-group",
  "back",
  "front",
  "notes",
  "ack",
  "ref-list",
  "author-queries",
]);

function createXhtmlElement(doc: Document, tagName: string): Element {
  const ns = doc.documentElement?.namespaceURI;
  return ns ? doc.createElementNS(ns, tagName) : doc.createElement(tagName);
}

const VOID_HTML_TAGS = new Set([
  "area", "base", "br", "col", "embed", "hr", "img", "input",
  "link", "meta", "param", "source", "track", "wbr",
]);

function expandEmptyNonVoidXmlTags(xmlStr: string): string {
  return xmlStr.replace(
    /<([a-zA-Z0-9:_-]+)\b((?:[^>"']|"[^"]*"|'[^']*')*?)\s*\/>/g,
    (full, tag: string, attrs: string) => {
      if (VOID_HTML_TAGS.has(tag.toLowerCase())) return full;
      return `<${tag}${attrs}></${tag}>`;
    }
  );
}

function stripWrapperNamespaces(xmlStr: string): string {
  const withoutNs = xmlStr.replace(/<([a-zA-Z0-9:_-]+)(\s[^>]*?)?>/g, (full, tag: string, attrs?: string) => {
    if (!attrs) return full;
    const cleaned = attrs
      .replace(/\s+xmlns=(?:"http:\/\/www\.w3\.org\/1999\/xhtml"|""|'http:\/\/www\.w3\.org\/1999\/xhtml'|'')/gi, "")
      .replace(/\s+xmlns:xml="http:\/\/www\.w3\.org\/XML\/1998\/namespace"/gi, "");
    return `<${tag}${cleaned}>`;
  });
  return expandEmptyNonVoidXmlTags(withoutNs);
}

function serializeXmlFragment(container: Element): string {
  if (typeof XMLSerializer !== "undefined") {
    const serializer = new XMLSerializer();
    let out = "";
    for (const child of Array.from(container.childNodes)) {
      out += serializer.serializeToString(child);
    }
    return stripWrapperNamespaces(out);
  }
  return stripWrapperNamespaces(container.innerHTML);
}

function convertStructuralSpansToDivs(containerNode: Element, doc: Document) {
  const spans = Array.from(containerNode.querySelectorAll("span[data-xml-tag]"));
  spans.forEach((span) => {
    const xmlTag = (span.getAttribute("data-xml-tag") || "").toLowerCase();
    const hasBlockChildren = span.querySelector("p, div, h1, h2, h3, h4, h5, h6, table, ul, ol, section, article, figure");
    if (STRUCTURAL_BLOCK_XML_TAGS.has(xmlTag) || hasBlockChildren) {
      const div = createXhtmlElement(doc, "div");
      Array.from(span.attributes).forEach((attr) => {
        div.setAttribute(attr.name, attr.value);
      });
      div.setAttribute("data-original-tag", "span");
      while (span.firstChild) {
        div.appendChild(span.firstChild);
      }
      if (span.parentNode) {
        span.parentNode.replaceChild(div, span);
      }
    }
  });
}

export interface XhtmlEnvelope {
  hasEnvelope: boolean;
  xmlDeclaration: string;
  doctype: string;
  htmlOpenTag: string;
  headRawXml: string;
  embeddedCss: string;
  linkedCssHrefs: string[];
}

/**
 * Extracts <?xml?>, <!DOCTYPE>, <html> attributes, <head> (including in-built <style>,
 * <link rel="stylesheet">, <title>, <meta>), and <body> inner HTML from a full XHTML document.
 */
export function extractXhtmlEnvelope(rawXhtml: string): {
  envelope: XhtmlEnvelope;
  bodyHtml: string;
} {
  if (!rawXhtml) {
    return {
      envelope: {
        hasEnvelope: false,
        xmlDeclaration: '<?xml version="1.0" encoding="UTF-8"?>',
        doctype: "",
        htmlOpenTag: '<html xmlns="http://www.w3.org/1999/xhtml">',
        headRawXml: "",
        embeddedCss: "",
        linkedCssHrefs: [],
      },
      bodyHtml: "",
    };
  }

  const xmlDeclMatch = rawXhtml.match(/^\s*(<\?xml\b[^?]*\?>)/i);
  const doctypeMatch = rawXhtml.match(/(<!DOCTYPE\b[^>]*>)/i);
  const htmlMatch = rawXhtml.match(/(<html\b[^>]*>)/i);
  const headMatch = rawXhtml.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i);
  const bodyMatch = rawXhtml.match(/<body\b[^>]*>([\s\S]*?)<\/body>/i);

  const headInner = headMatch ? headMatch[1] : "";
  const styleBlocks = Array.from(
    headInner.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi),
    (m) => m[1].trim()
  ).filter(Boolean);

  const linkedCssHrefs: string[] = [];
  for (const linkMatch of headInner.matchAll(/<link\b([^>]*)>/gi)) {
    const attrs = linkMatch[1] || "";
    const relMatch = attrs.match(/\brel=["']([^"']+)["']/i);
    const hrefMatch = attrs.match(/\bhref=["']([^"']+)["']/i);
    if (relMatch && /\bstylesheet\b/i.test(relMatch[1]) && hrefMatch?.[1]) {
      linkedCssHrefs.push(hrefMatch[1].trim());
    }
  }

  return {
    envelope: {
      hasEnvelope: Boolean(htmlMatch && bodyMatch),
      xmlDeclaration: xmlDeclMatch ? xmlDeclMatch[1] : '<?xml version="1.0" encoding="UTF-8"?>',
      doctype: doctypeMatch ? doctypeMatch[1] : "",
      htmlOpenTag: htmlMatch ? htmlMatch[1] : '<html xmlns="http://www.w3.org/1999/xhtml">',
      headRawXml: headMatch ? headMatch[0] : "",
      embeddedCss: styleBlocks.join("\n\n"),
      linkedCssHrefs,
    },
    bodyHtml: bodyMatch ? bodyMatch[1] : rawXhtml,
  };
}

/**
 * Reassembles a cleaned XHTML body back into its original document envelope,
 * keeping <html data-revision="...">, <style>, <link>, <title>, and <meta> intact.
 */
export function reassembleXhtmlDocument(bodyXhtml: string, env: XhtmlEnvelope | null): string {
  if (!env || !env.hasEnvelope) return bodyXhtml;
  return [
    env.xmlDeclaration,
    env.doctype,
    env.htmlOpenTag,
    env.headRawXml,
    `<body>\n${bodyXhtml}\n</body>`,
    "</html>",
  ]
    .filter(Boolean)
    .join("\n");
}

function prepareEditorCss(rawCss: string): string {
  if (!rawCss) return "";
  return rawCss
    .replace(/(^|[}\s,])html\s*\{/gi, "$1body.mce-content-body {")
    .replace(/(^|[}\s,])body\s*\{/gi, "$1body.mce-content-body {");
}

type InlineFormatFlags = {
  bold?: boolean;
  italic?: boolean;
  sup?: boolean;
  sub?: boolean;
};

const COMBINED_FORMAT_TABLE: Array<{
  key: string;
  flags: Required<InlineFormatFlags>;
}> = [
  { key: "bolditalicsuperscript", flags: { bold: true, italic: true, sup: true, sub: false } },
  { key: "bolditalicsubscript", flags: { bold: true, italic: true, sup: false, sub: true } },
  { key: "boldsuperscript", flags: { bold: true, italic: false, sup: true, sub: false } },
  { key: "boldsubscript", flags: { bold: true, italic: false, sup: false, sub: true } },
  { key: "italicsuperscript", flags: { bold: false, italic: true, sup: true, sub: false } },
  { key: "italicsubscript", flags: { bold: false, italic: true, sup: false, sub: true } },
  { key: "bolditalic", flags: { bold: true, italic: true, sup: false, sub: false } },
];

const INLINE_FORMAT_KEYS = new Map<string, InlineFormatFlags>([
  ["bold", { bold: true }],
  ["italic", { italic: true }],
  ["sup", { sup: true }],
  ["superscript", { sup: true }],
  ["sub", { sub: true }],
  ["subscript", { sub: true }],
  ["bolditalic", { bold: true, italic: true }],
  ["bolditalics", { bold: true, italic: true }],
  ["boldsuperscript", { bold: true, sup: true }],
  ["boldsubscript", { bold: true, sub: true }],
  ["italicsuperscript", { italic: true, sup: true }],
  ["italicsubscript", { italic: true, sub: true }],
  ["bolditalicsuperscript", { bold: true, italic: true, sup: true }],
  ["bolditalicsubscript", { bold: true, italic: true, sub: true }],
]);

const PROTECTED_OR_SPECIAL_ATTRS = ["data-run", "data-protected", "data-marker", "data-comment-id", "data-replacement", "data-xml-pi"];
const ALLOWED_FORMAT_SPAN_ATTRS = new Set(["class", "data-xml-tag", "data-name", "data-mce-style"]);

function getPureInlineFormatFlags(el: Element): InlineFormatFlags | null {
  const tag = el.tagName.toLowerCase();
  if (PROTECTED_OR_SPECIAL_ATTRS.some((a) => el.hasAttribute(a))) return null;
  if (el.classList.contains("tc-insert") || el.classList.contains("tc-delete") || el.classList.contains("doc-comment") || el.classList.contains("aq-target")) {
    return null;
  }

  const inD2idRun = Boolean(el.closest("[data-run], [data-protected]"));
  if (!inD2idRun) {
    if (tag === "strong" || tag === "b") return el.attributes.length === 0 ? { bold: true } : null;
    if (tag === "em" || tag === "i") return el.attributes.length === 0 ? { italic: true } : null;
    if (tag === "sup") return el.attributes.length === 0 ? { sup: true } : null;
    if (tag === "sub") return el.attributes.length === 0 ? { sub: true } : null;
  }
  if (tag !== "span") return null;

  for (const attr of Array.from(el.attributes)) {
    if (!ALLOWED_FORMAT_SPAN_ATTRS.has(attr.name.toLowerCase())) {
      return null;
    }
  }

  const classes = (el.getAttribute("class") || "").split(/\s+/).filter(Boolean);
  const xmlTag = (el.getAttribute("data-xml-tag") || "").toLowerCase();
  const dataName = (el.getAttribute("data-name") || "").toLowerCase();

  let matched: InlineFormatFlags | null = null;
  for (const cls of classes) {
    const f = INLINE_FORMAT_KEYS.get(cls.toLowerCase());
    if (!f) return null;
    matched = { ...(matched || {}), ...f };
  }
  if (xmlTag) {
    const f = INLINE_FORMAT_KEYS.get(xmlTag);
    if (!f) return null;
    matched = { ...(matched || {}), ...f };
  }
  if (dataName) {
    const f = INLINE_FORMAT_KEYS.get(dataName);
    if (!f) return null;
    matched = { ...(matched || {}), ...f };
  }
  return matched;
}

function formatSpecForFlags(flags: InlineFormatFlags): { cls: string; xmlTag: string; dataName: string } | null {
  const b = Boolean(flags.bold);
  const i = Boolean(flags.italic);
  const sup = Boolean(flags.sup);
  const sub = Boolean(flags.sub);
  if (!b && !i && !sup && !sub) return null;

  for (const entry of COMBINED_FORMAT_TABLE) {
    if (entry.flags.bold === b && entry.flags.italic === i && entry.flags.sup === sup && entry.flags.sub === sub) {
      return { cls: entry.key, xmlTag: entry.key, dataName: entry.key };
    }
  }
  if (b) return { cls: "bold", xmlTag: "bold", dataName: "bold" };
  if (i) return { cls: "italic", xmlTag: "italic", dataName: "italic" };
  if (sup) return { cls: "sup", xmlTag: "sup", dataName: "superscript" };
  return { cls: "sub", xmlTag: "sub", dataName: "subscript" };
}

function flagsEqual(a: InlineFormatFlags, b: InlineFormatFlags): boolean {
  return Boolean(a.bold) === Boolean(b.bold) &&
    Boolean(a.italic) === Boolean(b.italic) &&
    Boolean(a.sup) === Boolean(b.sup) &&
    Boolean(a.sub) === Boolean(b.sub);
}

function createStyledSpan(doc: Document, spec: { cls: string; xmlTag: string; dataName: string }): Element {
  const ns = doc.documentElement?.namespaceURI;
  const span = ns ? doc.createElementNS(ns, "span") : doc.createElement("span");
  span.setAttribute("class", spec.cls);
  span.setAttribute("data-xml-tag", spec.xmlTag);
  span.setAttribute("data-name", spec.dataName);
  return span;
}

function collapseCombinedInlineFormats(container: Element, doc: Document): void {
  const processChildren = (parent: Element) => {
    const children = Array.from(parent.childNodes);
    for (const child of children) {
      if (child.nodeType !== 1) continue;
      const el = child as Element;
      const pureFlags = getPureInlineFormatFlags(el);
      if (!pureFlags) {
        processChildren(el);
        continue;
      }

      // Collect leaf nodes inside this pure format root along with their effective merged flags
      const segments: Array<{ node: Node; flags: InlineFormatFlags }> = [];
      const collect = (node: Node, inherited: InlineFormatFlags) => {
        if (node.nodeType === 1) {
          const childEl = node as Element;
          const childFlags = getPureInlineFormatFlags(childEl);
          if (childFlags) {
            const nextFlags: InlineFormatFlags = {
              bold: Boolean(inherited.bold || childFlags.bold),
              italic: Boolean(inherited.italic || childFlags.italic),
              sup: childFlags.sub ? false : Boolean(inherited.sup || childFlags.sup),
              sub: childFlags.sup ? false : Boolean(inherited.sub || childFlags.sub),
            };
            Array.from(childEl.childNodes).forEach((gc) => collect(gc, nextFlags));
            return;
          }
          // Non-pure child element (e.g. tc-insert, mark): recursively normalize its internals, keep it atomic here
          processChildren(childEl);
        }
        segments.push({ node, flags: inherited });
      };

      collect(el, {});

      if (segments.length === 0) {
        parent.removeChild(el);
        continue;
      }

      const frag = doc.createDocumentFragment();
      let currentFlags: InlineFormatFlags | null = null;
      let currentWrapper: Element | null = null;

      for (const seg of segments) {
        const spec = formatSpecForFlags(seg.flags);
        if (!spec) {
          currentFlags = null;
          currentWrapper = null;
          frag.appendChild(seg.node);
          continue;
        }
        if (!currentWrapper || !currentFlags || !flagsEqual(currentFlags, seg.flags)) {
          currentWrapper = createStyledSpan(doc, spec);
          currentFlags = seg.flags;
          frag.appendChild(currentWrapper);
        }
        currentWrapper.appendChild(seg.node);
      }

      parent.replaceChild(frag, el);
    }
  };

  processChildren(container);
}

function expandCombinedInlineFormats(container: Element, doc: Document): void {
  const spans = Array.from(container.querySelectorAll("span"));
  for (const span of spans) {
    const flags = getPureInlineFormatFlags(span);
    if (!flags) continue;

    const activeSpecs: Array<{ cls: string; xmlTag: string; dataName: string }> = [];
    if (flags.bold) activeSpecs.push({ cls: "bold", xmlTag: "bold", dataName: "bold" });
    if (flags.italic) activeSpecs.push({ cls: "italic", xmlTag: "italic", dataName: "italic" });
    if (flags.sup) activeSpecs.push({ cls: "sup", xmlTag: "sup", dataName: "superscript" });
    if (flags.sub) activeSpecs.push({ cls: "sub", xmlTag: "sub", dataName: "subscript" });

    if (activeSpecs.length <= 1) {
      // Ensure single span also carries canonical class + data-xml-tag + data-name
      if (activeSpecs.length === 1) {
        span.setAttribute("class", activeSpecs[0].cls);
        span.setAttribute("data-xml-tag", activeSpecs[0].xmlTag);
        span.setAttribute("data-name", activeSpecs[0].dataName);
      }
      continue;
    }

    // Build nested wrappers so TinyMCE toolbar buttons toggle each style independently
    const outer = createStyledSpan(doc, activeSpecs[0]);
    let innerMost: Element = outer;
    for (let idx = 1; idx < activeSpecs.length; idx++) {
      const next = createStyledSpan(doc, activeSpecs[idx]);
      innerMost.appendChild(next);
      innerMost = next;
    }
    while (span.firstChild) {
      innerMost.appendChild(span.firstChild);
    }
    if (span.parentNode) {
      span.parentNode.replaceChild(outer, span);
    }
  }
}

function normalizeInlineFormatsInHtml(html: string, mode: "collapse" | "expand"): string {
  if (!html) return html;
  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, "text/html");
    if (!doc.body) return html;
    if (mode === "collapse") {
      collapseCombinedInlineFormats(doc.body, doc);
    } else {
      expandCombinedInlineFormats(doc.body, doc);
    }
    return doc.body.innerHTML;
  } catch {
    return html;
  }
}

function encodeProcessingInstructions(html: string): string {
  // Encode non-declaration XML processing instructions (e.g. <?tsp ...?>) so HTML5/TinyMCE preserves them
  return html.replace(/<\?(?!xml\b)([a-zA-Z_][\w:-]*)([\s\S]*?)\?>/gi, (full) => {
    return `<span data-xml-pi="1" data-pi-raw="${encodeURIComponent(full)}" contenteditable="false" style="display:none">\u200b</span>`;
  });
}

function decodeProcessingInstructionsInXmlString(xhtml: string): string {
  return xhtml.replace(
    /<span\b([^>]*\bdata-xml-pi="1"[^>]*)>[^<]*<\/span>/gi,
    (full, attrs: string) => {
      const rawMatch = attrs.match(/\bdata-pi-raw="([^"]+)"/i);
      if (!rawMatch) return full;
      try {
        return decodeURIComponent(rawMatch[1]);
      } catch {
        return full;
      }
    }
  );
}

const INTER_ITEM_RULES: Array<{ selector: string; allowedChildren: Set<string>; itemTag: string }> = [
  { selector: "ul, ol", allowedChildren: new Set(["li"]), itemTag: "li" },
  { selector: "table", allowedChildren: new Set(["caption", "colgroup", "thead", "tbody", "tfoot", "tr"]), itemTag: "tr" },
  { selector: "thead, tbody, tfoot", allowedChildren: new Set(["tr"]), itemTag: "tr" },
  { selector: "tr", allowedChildren: new Set(["td", "th"]), itemTag: "td" },
];

function serializeNodesFragment(nodes: Node[]): string {
  if (typeof XMLSerializer === "undefined") return "";
  const serializer = new XMLSerializer();
  return stripWrapperNamespaces(nodes.map((n) => serializer.serializeToString(n)).join(""));
}

function hoistInterItemSeparators(root: Element): void {
  for (const rule of INTER_ITEM_RULES) {
    const containers = Array.from(root.querySelectorAll(rule.selector));
    for (const container of containers) {
      const children = Array.from(container.childNodes);
      let lastAllowedEl: Element | null = null;
      let firstAllowedEl: Element | null = null;
      let pendingNodes: Node[] = [];
      let pendingHasElement = false;

      const flushPending = (targetEl: Element | null, attrName: "data-list-sep-before" | "data-list-sep-after") => {
        if (!targetEl || !pendingHasElement) {
          pendingNodes = [];
          pendingHasElement = false;
          return;
        }
        const serialized = serializeNodesFragment(pendingNodes);
        if (serialized) {
          const existing = targetEl.getAttribute(attrName);
          const merged = existing ? decodeURIComponent(existing) + serialized : serialized;
          targetEl.setAttribute(attrName, encodeURIComponent(merged));
        }
        for (const n of pendingNodes) {
          if (n.parentNode === container) container.removeChild(n);
        }
        pendingNodes = [];
        pendingHasElement = false;
      };

      for (const child of children) {
        if (child.nodeType === 1) {
          const el = child as Element;
          if (rule.allowedChildren.has(el.tagName.toLowerCase())) {
            if (!firstAllowedEl) {
              firstAllowedEl = el;
              flushPending(firstAllowedEl, "data-list-sep-before");
            } else {
              flushPending(lastAllowedEl, "data-list-sep-after");
            }
            lastAllowedEl = el;
            continue;
          }
          pendingHasElement = true;
          pendingNodes.push(child);
        } else if (child.nodeType === 3) {
          if ((child.nodeValue || "").trim() !== "") {
            pendingHasElement = true;
          }
          if (pendingNodes.length > 0 || (child.nodeValue || "").trim() !== "") {
            pendingNodes.push(child);
          }
        }
      }
      flushPending(lastAllowedEl, "data-list-sep-after");
    }
  }
}

function parseFragmentNodes(fragmentXml: string, targetDoc: Document): Node[] {
  const parser = new DOMParser();
  const wrapped = `<div xmlns="http://www.w3.org/1999/xhtml">${fragmentXml}</div>`;
  const fragDoc = parser.parseFromString(wrapped, "text/xml");
  if (fragDoc.querySelector("parsererror")) {
    const htmlDoc = parser.parseFromString(fragmentXml, "text/html");
    return Array.from(htmlDoc.body?.childNodes || []).map((n) => targetDoc.importNode(n, true));
  }
  return Array.from(fragDoc.documentElement.childNodes).map((n) => targetDoc.importNode(n, true));
}

function restoreInterItemSeparators(root: Element, doc: Document): void {
  const targets = Array.from(root.querySelectorAll("[data-list-sep-before], [data-list-sep-after]"));
  for (const el of targets) {
    const beforeVal = el.getAttribute("data-list-sep-before");
    if (beforeVal && el.parentNode) {
      el.removeAttribute("data-list-sep-before");
      try {
        for (const node of parseFragmentNodes(decodeURIComponent(beforeVal), doc)) {
          el.parentNode.insertBefore(node, el);
        }
      } catch {
        // ignore malformed stored fragment
      }
    }
    const afterVal = el.getAttribute("data-list-sep-after");
    if (afterVal && el.parentNode) {
      el.removeAttribute("data-list-sep-after");
      try {
        const refNode = el.nextSibling;
        for (const node of parseFragmentNodes(decodeURIComponent(afterVal), doc)) {
          el.parentNode.insertBefore(node, refNode);
        }
      } catch {
        // ignore malformed stored fragment
      }
    }
  }
}

const P_DISALLOWED_CHILD_BLOCKS = new Set(["div", "figure", "table", "ul", "ol", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]);

function detachBlocksFromParagraphs(root: Element): void {
  const paragraphs = Array.from(root.querySelectorAll("p"));
  for (const p of paragraphs) {
    if (!p.parentNode) continue;
    const children = Array.from(p.childNodes);
    let firstTrailingBlockIdx = children.length;
    for (let idx = children.length - 1; idx >= 0; idx--) {
      const node = children[idx];
      if (node.nodeType === 3 && (node.nodeValue || "").trim() === "") {
        continue;
      }
      if (node.nodeType === 1) {
        const el = node as Element;
        if (P_DISALLOWED_CHILD_BLOCKS.has(el.tagName.toLowerCase()) || el.getAttribute("data-in-p") === "1") {
          firstTrailingBlockIdx = idx;
          continue;
        }
      }
      break;
    }

    if (firstTrailingBlockIdx >= children.length) continue;

    let insertRef: Node | null = p.nextSibling;
    for (let idx = firstTrailingBlockIdx; idx < children.length; idx++) {
      const node = children[idx];
      if (node.nodeType === 1) {
        (node as Element).setAttribute("data-restore-into-p", "1");
      }
      p.parentNode.insertBefore(node, insertRef);
    }
  }
}

function restoreBlocksIntoParagraphs(root: Element): void {
  const detached = Array.from(root.querySelectorAll('[data-restore-into-p="1"]'));
  for (const el of detached) {
    el.removeAttribute("data-restore-into-p");
    // Walk backwards across optional whitespace text nodes to find the owning <p>
    let prev: Node | null = el.previousSibling;
    const between: Node[] = [];
    while (prev && prev.nodeType === 3 && (prev.nodeValue || "").trim() === "") {
      between.unshift(prev);
      prev = prev.previousSibling;
    }
    if (prev && prev.nodeType === 1 && (prev as Element).tagName.toLowerCase() === "p") {
      for (const ws of between) {
        prev.appendChild(ws);
      }
      prev.appendChild(el);
    }
  }
}

function replaceNamedHtmlEntities(xhtml: string): string {
  return xhtml
    .replace(/&nbsp;/g, "&#160;")
    .replace(/&ensp;/g, "&#8194;")
    .replace(/&emsp;/g, "&#8195;")
    .replace(/&thinsp;/g, "&#8201;")
    .replace(/&mdash;/g, "&#8212;")
    .replace(/&ndash;/g, "&#8211;")
    .replace(/&hellip;/g, "&#8230;")
    .replace(/&ldquo;/g, "&#8220;")
    .replace(/&rdquo;/g, "&#8221;")
    .replace(/&lsquo;/g, "&#8216;")
    .replace(/&rsquo;/g, "&#8217;")
    .replace(/&copy;/g, "&#169;")
    .replace(/&reg;/g, "&#174;")
    .replace(/&trade;/g, "&#8482;")
    .replace(/&times;/g, "&#215;")
    .replace(/&minus;/g, "&#8722;")
    .replace(/&plusmn;/g, "&#177;")
    .replace(/&deg;/g, "&#176;");
}

function normalizeVoidElementsForXml(xhtml: string): string {
  return xhtml.replace(
    /<(col|img|hr|br|source|wbr)\b((?:[^>"']|"[^"]*"|'[^']*')*?)(?<!\/)>/gi,
    "<$1$2 />"
  );
}

export function parseAuthorQueriesToEditorHtml(rawHtml: string, fileId?: string): string {
  if (!rawHtml) return rawHtml;

  // Extract <body> first when a full XHTML document is passed, so DOM parsing focuses cleanly on body nodes
  const { bodyHtml } = extractXhtmlEnvelope(rawHtml);
  let workingHtml = bodyHtml || rawHtml;

  // Clean raw MS Word HYPERLINK bookmark field instruction codes (e.g., HYPERLINK \l "ref_4")
  workingHtml = workingHtml.replace(/HYPERLINK\s+(?:\\[a-zA-Z0-9_-]+\s*)*(?:"[^"]*"|'[^']*'|[^\s<>()]+)\s*/gi, "");

  // Encode XML processing instructions (e.g. <?tsp ...?>) before DOM / TinyMCE parsing
  workingHtml = encodeProcessingInstructions(workingHtml);

  try {
    const parser = new DOMParser();
    let doc: Document | null = null;
    let isXmlDoc = false;

    // Try XML parsing first to preserve inline span wrappers around block elements without parser splitting
    try {
      const wrappedForXml = workingHtml.trim().startsWith("<")
        ? `<div xmlns="http://www.w3.org/1999/xhtml">${workingHtml}</div>`
        : `<div>${workingHtml}</div>`;
      const xmlDoc = parser.parseFromString(wrappedForXml, "text/xml");
      if (!xmlDoc.querySelector("parsererror")) {
        doc = xmlDoc;
        isXmlDoc = true;
      }
    } catch (_) {
      doc = null;
    }

    if (!doc) {
      // String-level pre-replacement fallback for structural XML spans before text/html parsing
      let preprocessedHtml = workingHtml;
      STRUCTURAL_BLOCK_XML_TAGS.forEach((tag) => {
        const regexOpen = new RegExp(`<span(\\s+[^>]*\\bdata-xml-tag="${tag}"[^>]*)>`, "gi");
        preprocessedHtml = preprocessedHtml.replace(regexOpen, `<div data-original-tag="span"$1>`);
      });
      doc = parser.parseFromString(preprocessedHtml, "text/html");
    }

    const root = doc ? (doc.body || doc.documentElement) : null;
    if (doc && root) {
      convertStructuralSpansToDivs(root, doc);
      expandCombinedInlineFormats(root, doc);
      hoistInterItemSeparators(root);
      detachBlocksFromParagraphs(root);
    }

    // 1. Transform empty graphic tags into preview <img> tags; keep existing <span data-xml-tag="graphic"><img></span> wrappers intact
    const graphicNodes = doc.querySelectorAll('[data-xml-tag="graphic"], graphic');
    graphicNodes.forEach((node) => {
      if (node.querySelector("img")) {
        return;
      }
      const origHref = node.getAttribute("href") || node.getAttribute("xlink:href") || node.getAttribute("data-original-href") || "";
      const filename = origHref.split(/[/\\]/).pop() || "";
      const effectiveFileId = fileId || "175";
      const assetUrl = filename
        ? `/api/v2/files/${effectiveFileId}/asset/${encodeURIComponent(filename)}`
        : origHref;

      const img = createXhtmlElement(doc!, "img");
      img.setAttribute("data-xml-tag", "graphic");
      img.setAttribute("data-original-href", origHref);
      const origTag = node.tagName.toLowerCase();
      if (origTag !== "span") {
        img.setAttribute("data-original-graphic-tag", origTag);
      }
      const extraAttrs: Record<string, string> = {};
      for (const attr of Array.from(node.attributes)) {
        if (!["data-xml-tag", "href", "xlink:href", "data-original-href"].includes(attr.name)) {
          extraAttrs[attr.name] = attr.value;
        }
      }
      if (Object.keys(extraAttrs).length > 0) {
        img.setAttribute("data-original-attrs", JSON.stringify(extraAttrs));
      }
      img.setAttribute("src", assetUrl);
      img.setAttribute("alt", "Figure");
      img.className = "editor-figure-img";

      if (node.parentNode) {
        node.parentNode.insertBefore(img, node);
        while (node.firstChild) {
          node.parentNode.insertBefore(node.firstChild, node);
        }
        node.parentNode.removeChild(node);
      }
    });

    // 1b. Transform standard <img> tags with relative src into backend asset URLs
    const imgNodes = doc.querySelectorAll("img");
    imgNodes.forEach((img) => {
      const currentSrc = img.getAttribute("src") || "";
      if (!currentSrc) return;

      const effectiveFileId = fileId || "175";
      const isAssetUrl = currentSrc.includes("/api/v2/files/");
      const isAbsolute = currentSrc.startsWith("http://") || currentSrc.startsWith("https://") || currentSrc.startsWith("data:");

      if (isAssetUrl) {
        if (fileId && currentSrc.includes("/api/v2/files/175/asset/")) {
          const updatedSrc = currentSrc.replace("/api/v2/files/175/asset/", `/api/v2/files/${fileId}/asset/`);
          img.setAttribute("src", updatedSrc);
        }
      } else if (!isAbsolute) {
        const origSrc = img.getAttribute("data-original-src") || currentSrc;
        const filename = origSrc.split(/[/\\]/).pop() || "";
        const assetUrl = `/api/v2/files/${effectiveFileId}/asset/${encodeURIComponent(filename)}`;

        img.setAttribute("data-original-src", origSrc);
        img.setAttribute("src", assetUrl);
      }
    });

    // 2. Transform span/fig tags into <figure> elements while leaving existing <div data-xml-tag="fig"> untouched
    const figNodes = doc.querySelectorAll('[data-xml-tag="fig"], fig');
    figNodes.forEach((node) => {
      const origTag = node.tagName.toLowerCase();
      if (origTag === "div" || origTag === "figure") {
        return;
      }
      const figure = createXhtmlElement(doc!, "figure");
      figure.setAttribute("data-xml-tag", "fig");
      figure.setAttribute("data-original-fig-tag", origTag);
      const existingClass = node.getAttribute("class") || "";
      figure.setAttribute("class", existingClass ? `figure-container ${existingClass}` : "figure-container");

      Array.from(node.attributes).forEach((attr) => {
        if (attr.name !== "data-xml-tag" && attr.name !== "class") {
          figure.setAttribute(attr.name, attr.value);
        }
      });

      while (node.firstChild) {
        figure.appendChild(node.firstChild);
      }

      if (node.parentNode) {
        node.parentNode.replaceChild(figure, node);
      }
    });

    let counter = 1;
    let htmlStr = doc.body
      ? doc.body.innerHTML
      : isXmlDoc && doc.documentElement
      ? serializeXmlFragment(doc.documentElement)
      : doc.documentElement && doc.documentElement.tagName.toLowerCase() === "div"
      ? doc.documentElement.innerHTML
      : workingHtml;

    // Pattern 1: Highlight + Query pairs
    htmlStr = htmlStr.replace(
      /<!--\s*<highlight>\s*-->([\s\S]*?)<!--\s*<\/highlight>\s*-->\s*<!--\s*<query[^>]*>\s*-->([\s\S]*?)<!--\s*<\/query>\s*-->/gi,
      (_, targetContent, queryContent) => {
        const aqId = `aq_${counter++}`;
        const cleanTarget = String(targetContent).trim();
        const cleanQuery = String(queryContent).trim().replace(/^(?:--\s*>|<--\s*)/g, "").replace(/<--$/g, "").trim().replace(/"/g, "&quot;");
        return `<mark class="doc-comment aq-target" data-comment-id="${aqId}" data-author="Author Query (AQ)" data-date="${new Date().toISOString()}" data-comment="${cleanQuery}">${cleanTarget}</mark>`;
      }
    );

    // Pattern 2: Standalone Form 1 (<!-- QUERY: <query...>...</query> -->)
    htmlStr = htmlStr.replace(
      /<!--\s*QUERY:\s*(<query[^>]*>([\s\S]*?)<\/query>)\s*-->/gi,
      (_, xmlStr, queryContent) => {
        const aqId = `aq_${counter++}`;
        const cleanQuery = String(queryContent).trim().replace(/"/g, "&quot;");
        return `<mark class="doc-comment aq-target" data-comment-id="${aqId}" data-author="Author Query (AQ)" data-date="${new Date().toISOString()}" data-comment="${cleanQuery}">💬 AQ</mark>`;
      }
    );

    // Pattern 3: Standalone Form 2 (<!--<query>-->...<!--</query>-->)
    htmlStr = htmlStr.replace(
      /<!--\s*<query[^>]*>\s*-->([\s\S]*?)<!--\s*<\/query>\s*-->/gi,
      (_, queryContent) => {
        const aqId = `aq_${counter++}`;
        const cleanQuery = String(queryContent).trim().replace(/^(?:--\s*>|<--\s*)/g, "").replace(/<--$/g, "").trim().replace(/"/g, "&quot;");
        return `<mark class="doc-comment aq-target" data-comment-id="${aqId}" data-author="Author Query (AQ)" data-date="${new Date().toISOString()}" data-comment="${cleanQuery}">💬 AQ</mark>`;
      }
    );

    return htmlStr;
  } catch (err) {
    console.error("Error parsing editor HTML:", err);
    return rawHtml;
  }
}

export function serializeEditorHtmlToXhtml(editorHtml: string): string {
  if (!editorHtml) return editorHtml;

  // Normalize HTML entities and void tags before XML DOM parsing so list/p nesting isn't mangled by text/html rules
  let xhtml = normalizeVoidElementsForXml(replaceNamedHtmlEntities(editorHtml));

  // Restore structural containers, nested data-in-p blocks, list separators, figures, graphics, and inline formats
  try {
    const parser = new DOMParser();
    let doc: Document | null = null;
    let isXmlDoc = false;
    try {
      const wrappedForXml = `<div xmlns="http://www.w3.org/1999/xhtml">${xhtml}</div>`;
      const xmlDoc = parser.parseFromString(wrappedForXml, "text/xml");
      if (!xmlDoc.querySelector("parsererror")) {
        doc = xmlDoc;
        isXmlDoc = true;
      }
    } catch {
      doc = null;
    }

    if (!doc) {
      doc = parser.parseFromString(xhtml, "text/html");
    }

    const root = doc.body || doc.documentElement;
    if (root) {
      // 1. Restore <div data-original-tag="span"...> back to <span>
      const divsToRevert = Array.from(root.querySelectorAll('[data-original-tag="span"]'));
      divsToRevert.forEach((div) => {
        const span = createXhtmlElement(doc!, "span");
        Array.from(div.attributes).forEach((attr) => {
          if (attr.name !== "data-original-tag") {
            span.setAttribute(attr.name, attr.value);
          }
        });
        while (div.firstChild) {
          span.appendChild(div.firstChild);
        }
        if (div.parentNode) {
          div.parentNode.replaceChild(span, div);
        }
      });

      // 2. Restore <figure> elements created from span/fig tags back to their original tag
      const figures = Array.from(root.querySelectorAll("figure"));
      figures.forEach((fig) => {
        const origTag = fig.getAttribute("data-original-fig-tag") || "span";
        const restored = createXhtmlElement(doc!, origTag);
        if (origTag !== "fig") {
          restored.setAttribute("data-xml-tag", "fig");
        }
        Array.from(fig.attributes).forEach((attr) => {
          if (attr.name === "data-original-fig-tag" || attr.name === "data-xml-tag") return;
          if (attr.name === "class") {
            const cleanedCls = attr.value.split(/\s+/).filter((c) => c !== "figure-container").join(" ").trim();
            if (cleanedCls) restored.setAttribute("class", cleanedCls);
            return;
          }
          restored.setAttribute(attr.name, attr.value);
        });
        while (fig.firstChild) {
          restored.appendChild(fig.firstChild);
        }
        if (fig.parentNode) {
          fig.parentNode.replaceChild(restored, fig);
        }
      });

      // 3. Restore synthesized <img data-xml-tag="graphic"> and standard relative <img data-original-src>
      const imgs = Array.from(root.querySelectorAll("img"));
      imgs.forEach((img) => {
        if (img.getAttribute("data-xml-tag") === "graphic") {
          const origHrefAttr = img.getAttribute("data-original-href") || img.getAttribute("data-original-src");
          let href = origHrefAttr || img.getAttribute("src") || "";
          href = href.replace(/^.*?\/asset\//, "");
          try {
            href = decodeURIComponent(href);
          } catch {}
          const origTag = img.getAttribute("data-original-graphic-tag") || "span";
          const graphic = createXhtmlElement(doc!, origTag);
          if (origTag !== "graphic") {
            graphic.setAttribute("data-xml-tag", "graphic");
          }
          const extraAttrsRaw = img.getAttribute("data-original-attrs");
          if (extraAttrsRaw) {
            try {
              const extraAttrs = JSON.parse(extraAttrsRaw) as Record<string, string>;
              for (const [k, v] of Object.entries(extraAttrs)) {
                graphic.setAttribute(k, v);
              }
            } catch {}
          }
          graphic.setAttribute("href", href);
          if (img.parentNode) {
            img.parentNode.replaceChild(graphic, img);
          }
          return;
        }

        const origSrc = img.getAttribute("data-original-src");
        if (origSrc) {
          img.setAttribute("src", origSrc);
          img.removeAttribute("data-original-src");
          return;
        }
        const curSrc = img.getAttribute("src") || "";
        const assetMatch = curSrc.match(/\/api\/v2\/files\/\d+\/asset\/([^"]+)$/i);
        if (assetMatch) {
          try {
            img.setAttribute("src", decodeURIComponent(assetMatch[1]));
          } catch {
            img.setAttribute("src", assetMatch[1]);
          }
        }
      });

      // 4. Collapse nested inline format spans, then restore inter-item separators & data-in-p blocks
      collapseCombinedInlineFormats(root, doc);
      restoreInterItemSeparators(root, doc);
      restoreBlocksIntoParagraphs(root);

      xhtml = isXmlDoc ? serializeXmlFragment(root) : stripWrapperNamespaces(root.innerHTML);
    }
  } catch (err) {
    console.error("Error reverting editor HTML to XHTML:", err);
  }

  // Decode encoded XML processing instructions (e.g. <?tsp ...?>)
  xhtml = decodeProcessingInstructionsInXmlString(xhtml);

  // 1. Remove MS Word Office namespace tags (<o:p></o:p>, <o:p/>)
  xhtml = xhtml.replace(/<o:p\b[^>]*>[\s\S]*?<\/o:p>/gi, "");
  xhtml = xhtml.replace(/<\/?o:p\b[^>]*>/gi, "");

  // 2. Remove unstyled <span lang="..."> wrappers
  xhtml = xhtml.replace(/<span\s+lang="[^"]*"\s*>(.*?)<\/span>/gi, "$1");

  // 3. Remove Word inline mso- styles & unnecessary font/color styles from inserted paragraphs
  xhtml = xhtml.replace(/style="[^"]*mso-[^"]*"/gi, (match) => {
    const cleanedStyle = match
      .replace(/mso-[^;"]+;?/gi, "")
      .replace(/font-size:[^;"]+;?/gi, "")
      .replace(/font-family:[^;"]+;?/gi, "")
      .replace(/line-height:[^;"]+;?/gi, "")
      .replace(/color:[^;"]+;?/gi, "")
      .replace(/text-align:[^;"]+;?/gi, "")
      .replace(/style="\s*"/gi, "");
    return cleanedStyle === 'style=""' ? "" : cleanedStyle;
  });

  // 4. Clean MS Word table & cell attributes
  xhtml = xhtml.replace(/\s+align="left"/gi, "");
  xhtml = xhtml.replace(/\s+mso-[a-z-]+="[^"]*"/gi, "");
  xhtml = xhtml.replace(/\s+cellspacing="[^"]*"/gi, "");
  xhtml = xhtml.replace(/\s+cellpadding="[^"]*"/gi, "");

  // 5. Ensure self-closing void elements in XHTML (<col/>, <img/>, <hr/>, <br/>)
  xhtml = xhtml.replace(/<col(\s+[^>]*?)?(?<!\/)>/gi, "<col$1 />");
  xhtml = xhtml.replace(/<img(\s+[^>]*?)?(?<!\/)>/gi, "<img$1 />");
  xhtml = xhtml.replace(/<hr(\s+[^>]*?)?(?<!\/)>/gi, "<hr$1 />");
  xhtml = xhtml.replace(/<br(\s+[^>]*?)?(?<!\/)>/gi, "<br$1 />");

  // 6. Ensure every <p> tag without data-xml-tag gets data-xml-tag="p"
  xhtml = xhtml.replace(/<p\b(?![^>]*\bdata-xml-tag=)([^>]*)>/gi, (match, attrs) => {
    const cleanAttrs = attrs
      .replace(/class="(?:LL-FIRST|MsoNormal|T\d*|Para-FL)"/gi, "")
      .replace(/\s+/g, " ")
      .trim();
    return cleanAttrs ? `<p data-xml-tag="p" ${cleanAttrs}>` : `<p data-xml-tag="p">`;
  });

  // 7. Serialize AQ mark elements into XHTML comments
  xhtml = xhtml.replace(
    /<mark[^>]*class="[^"]*aq-target[^"]*"[^>]*data-comment="([^"]+)"[^>]*>([\s\S]*?)<\/mark>/gi,
    (_, encodedComment, innerText) => {
      const rawComment = String(encodedComment).replace(/&quot;/g, '"');
      const cleanText = String(innerText).trim();
      if (cleanText && cleanText !== '💬 AQ') {
        return `<!--<highlight>-->${cleanText}<!--</highlight>--><!--<query>--> ${rawComment} <!--</query>-->`;
      }
      return `<!--<query>--> ${rawComment} <!--</query>-->`;
    }
  );

  // 8. Convert named HTML entities (like &nbsp;) to numeric XML character references so XHTML is valid XML
  xhtml = xhtml.replace(/&nbsp;/g, "&#160;");
  xhtml = xhtml.replace(/&mdash;/g, "&#8212;");
  xhtml = xhtml.replace(/&ndash;/g, "&#8211;");
  xhtml = xhtml.replace(/&hellip;/g, "&#8230;");
  xhtml = xhtml.replace(/&ldquo;/g, "&#8220;");
  xhtml = xhtml.replace(/&rdquo;/g, "&#8221;");
  xhtml = xhtml.replace(/&lsquo;/g, "&#8216;");
  xhtml = xhtml.replace(/&rsquo;/g, "&#8217;");
  xhtml = xhtml.replace(/&copy;/g, "&#169;");
  xhtml = xhtml.replace(/&reg;/g, "&#174;");
  xhtml = xhtml.replace(/&trade;/g, "&#8482;");

  return xhtml;
}

export const TinyMceEditor = forwardRef<TinyMceEditorHandle, TinyMceEditorProps>(
  function TinyMceEditor(
    {
      initialContent,
      onSave,
      isSaving = false,
      saveLabel = "Save XHTML",
      documentTitle,
      height = "calc(100vh - 48px)",
      trackChangesEnabled = true,
      onTrackChangesToggle,
      onContentChange,
      styles,
      currentUser = "Compositor",
      fileId,
      customCss = "",
      preserveDocumentEnvelope = true,
      leftViewMode,
      onToggleLeftViewMode,
      onShowUpdatedXml,
      onShowPdfProof,
      isConvertingXml = false,
      readOnly = false,
    }: TinyMceEditorProps,
    ref
  ) {
    const initialExtracted = extractXhtmlEnvelope(initialContent || "");
    const envelopeRef = useRef<XhtmlEnvelope>(initialExtracted.envelope);
    const preserveEnvelopeRef = useRef<boolean>(preserveDocumentEnvelope);
    const [embeddedCss, setEmbeddedCss] = useState<string>(() => initialExtracted.envelope.embeddedCss);
    const [content, setContent] = useState(() => parseAuthorQueriesToEditorHtml(initialContent || "", fileId));
    const [tcEnabled, setTcEnabled] = useState(trackChangesEnabled);
    const [isDirty, setIsDirty] = useState(false);
    const [savedAt, setSavedAt] = useState<Date | null>(null);
    const [comments, setComments] = useState<CommentItem[]>([]);
    const [activeCommentId, setActiveCommentId] = useState<string | null>(null);
    const [showCommentsSidebar, setShowCommentsSidebar] = useState(false);
    const [isCommentModalOpen, setIsCommentModalOpen] = useState(false);
    const [pendingSelectedText, setPendingSelectedText] = useState("");
    const [commentInputText, setCommentInputText] = useState("");
    const [replyInputMap, setReplyInputMap] = useState<Record<string, string>>({});
    const [commentFilter, setCommentFilter] = useState<"all" | "active" | "resolved">("all");

    const contentRef = useRef(content);
    const editorRef = useRef<any>(null);
    const tcEnabledRef = useRef(tcEnabled);
    const currentUserRef = useRef(currentUser);
    const combinedCss = [prepareEditorCss(customCss), prepareEditorCss(embeddedCss)]
      .filter(Boolean)
      .join("\n\n");
    const customCssRef = useRef(combinedCss);

    const injectCustomCssIntoEditor = (editor: any, cssText: string) => {
      if (!editor || !editor.getDoc) return;
      try {
        const doc = editor.getDoc();
        if (!doc || !doc.head) return;
        let styleEl = doc.getElementById("indesign-custom-css");
        if (!styleEl) {
          styleEl = doc.createElement("style");
          styleEl.id = "indesign-custom-css";
          doc.head.appendChild(styleEl);
        }
        styleEl.textContent = cssText || "";
      } catch (err) {
        console.error("Failed to inject customCss into TinyMCE iframe:", err);
      }
    };

    // Sync refs to prevent stale closure issues in TinyMCE event listeners
    useEffect(() => {
      tcEnabledRef.current = tcEnabled;
    }, [tcEnabled]);

    useEffect(() => {
      currentUserRef.current = currentUser;
    }, [currentUser]);

    useEffect(() => {
      preserveEnvelopeRef.current = preserveDocumentEnvelope;
    }, [preserveDocumentEnvelope]);

    // Dynamically inject/update combined external + in-built CSS inside TinyMCE iframe whenever it changes
    useEffect(() => {
      customCssRef.current = combinedCss;
      injectCustomCssIntoEditor(editorRef.current, combinedCss);
    }, [combinedCss]);

    // Keep contentRef up to date for useImperativeHandle
    useEffect(() => {
      contentRef.current = content;
    }, [content]);

    // Handle initialContent and fileId changes
    useEffect(() => {
      const extracted = extractXhtmlEnvelope(initialContent || "");
      envelopeRef.current = extracted.envelope;
      setEmbeddedCss(extracted.envelope.embeddedCss);
      const processed = parseAuthorQueriesToEditorHtml(initialContent || "", fileId);
      setContent(processed);
      setIsDirty(false);
    }, [initialContent, fileId]);

    // Extract comments from HTML content when loaded
    useEffect(() => {
      if (!initialContent) return;
      try {
        const processed = parseAuthorQueriesToEditorHtml(initialContent, fileId);
        const parser = new DOMParser();
        const doc = parser.parseFromString(processed, "text/html");
        const commentMarks = doc.querySelectorAll("mark.doc-comment");
        const extracted: CommentItem[] = [];

        commentMarks.forEach((mark) => {
          const id = mark.getAttribute("data-comment-id") || String(Math.random());
          const author = mark.getAttribute("data-author") || "Reviewer";
          const date = mark.getAttribute("data-date") || new Date().toISOString();
          const text = mark.getAttribute("data-comment") || "Comment on selection";
          const selectedText = mark.textContent || "";
          
          if (!extracted.some(c => c.id === id)) {
            extracted.push({ id, author, date, text, selectedText, isResolved: false, replies: [] });
          }
        });
        setComments(extracted);
      } catch (err) {
        console.error("Failed to parse initial comments:", err);
      }
    }, [initialContent]);

    // Expose the editor.getHTML method via ref
    useImperativeHandle(
      ref,
      () => ({
        editor: {
          getHTML: () => {
            const raw = editorRef.current ? editorRef.current.getContent() : contentRef.current;
            const cleanedBody = serializeEditorHtmlToXhtml(raw);
            return preserveEnvelopeRef.current
              ? reassembleXhtmlDocument(cleanedBody, envelopeRef.current)
              : cleanedBody;
          },
        },
        triggerCommentDialog: () => {
          handleOpenCommentModal();
        },
      }),
      []
    );

    const handleSaveClick = async () => {
      if (readOnly) return;
      const rawHtml = editorRef.current ? editorRef.current.getContent() : content;
      const cleanedBody = serializeEditorHtmlToXhtml(rawHtml);
      const cleanHtml = preserveEnvelopeRef.current
        ? reassembleXhtmlDocument(cleanedBody, envelopeRef.current)
        : cleanedBody;
      await onSave(cleanHtml);
      setIsDirty(false);
      setSavedAt(new Date());
    };

    // Track Changes Acceptance Logic
    // Word-style: with text selected, Accept / Reject every tracked change the
    // selection touches (all authors); with just a caret, the change under it.
    const resolveChangesInSelection = (accept: boolean): boolean => {
      const editor = editorRef.current;
      if (!editor) return false;
      const rng = editor.selection.getRng();
      if (!rng || rng.collapsed) return false;
      const doc = editor.getDoc();
      const hits = Array.from(
        doc.querySelectorAll<HTMLElement>("ins.tc-insert, span.tc-insert, del.tc-delete, span.tc-delete"),
      ).filter((el: HTMLElement) => rng.intersectsNode(el));
      if (hits.length === 0) return false;
      hits.forEach((el) => {
        const isIns = el.matches("ins.tc-insert, span.tc-insert");
        // accept: unwrap ins, drop del; reject: drop ins, unwrap del
        editor.dom.remove(el, accept ? isIns : !isIns);
      });
      editor.nodeChanged();
      editor.undoManager.add();
      setIsDirty(true);
      return true;
    };

    const acceptCurrentChange = () => {
      const editor = editorRef.current;
      if (!editor) return;
      if (resolveChangesInSelection(true)) return;
      const node = editor.selection.getNode();
      const ins = editor.dom.getParent(node, "ins.tc-insert, span.tc-insert");
      const del = editor.dom.getParent(node, "del.tc-delete, span.tc-delete");

      if (ins) {
        editor.dom.remove(ins, true); // Unwrap <ins>/<span> keeping inner text
        editor.nodeChanged();
        editor.undoManager.add();
        setIsDirty(true);
      } else if (del) {
        editor.dom.remove(del); // Remove <del>/<span> entirely
        editor.nodeChanged();
        editor.undoManager.add();
        setIsDirty(true);
      }
    };

    const rejectCurrentChange = () => {
      const editor = editorRef.current;
      if (!editor) return;
      if (resolveChangesInSelection(false)) return;
      const node = editor.selection.getNode();
      const ins = editor.dom.getParent(node, "ins.tc-insert, span.tc-insert");
      const del = editor.dom.getParent(node, "del.tc-delete, span.tc-delete");

      if (ins) {
        editor.dom.remove(ins); // Remove inserted text
        editor.nodeChanged();
        editor.undoManager.add();
        setIsDirty(true);
      } else if (del) {
        editor.dom.remove(del, true); // Unwrap <del>/<span> restoring text
        editor.nodeChanged();
        editor.undoManager.add();
        setIsDirty(true);
      }
    };

    const acceptAllChanges = () => {
      const editor = editorRef.current;
      if (!editor) return;
      
      const doc = editor.getDoc();
      const insList = doc.querySelectorAll("ins.tc-insert, span.tc-insert");
      insList.forEach((ins: Element) => {
        editor.dom.remove(ins, true);
      });

      const delList = doc.querySelectorAll("del.tc-delete, span.tc-delete");
      delList.forEach((del: Element) => {
        editor.dom.remove(del);
      });

      editor.nodeChanged();
      editor.undoManager.add();
      setIsDirty(true);
    };

    const rejectAllChanges = () => {
      const editor = editorRef.current;
      if (!editor) return;

      const doc = editor.getDoc();
      const insList = doc.querySelectorAll("ins.tc-insert, span.tc-insert");
      insList.forEach((ins: Element) => {
        editor.dom.remove(ins);
      });

      const delList = doc.querySelectorAll("del.tc-delete, span.tc-delete");
      delList.forEach((del: Element) => {
        editor.dom.remove(del, true);
      });

      editor.nodeChanged();
      editor.undoManager.add();
      setIsDirty(true);
    };

    // Comment Handling with Interactive Modal & Replies
    const handleOpenCommentModal = () => {
      const editor = editorRef.current;
      if (!editor) return;

      const selectedText = editor.selection.getContent({ format: "text" });
      if (!selectedText || !selectedText.trim()) {
        alert("Please select text in the editor to add a comment.");
        return;
      }

      setPendingSelectedText(selectedText);
      setCommentInputText("");
      setIsCommentModalOpen(true);
    };

    const handleConfirmAddComment = () => {
      if (!commentInputText.trim()) return;

      const editor = editorRef.current;
      if (!editor) return;

      const commentId = "cmt_" + Date.now();
      const dateStr = new Date().toISOString();

      const markHtml = `<mark class="doc-comment" data-comment-id="${commentId}" data-author="${currentUser}" data-date="${dateStr}" data-comment="${commentInputText.replace(/"/g, "&quot;")}">${pendingSelectedText}</mark>`;
      editor.selection.setContent(markHtml);
      editor.undoManager.add();

      const newComment: CommentItem = {
        id: commentId,
        author: currentUser,
        date: dateStr,
        text: commentInputText,
        selectedText: pendingSelectedText,
        isResolved: false,
        replies: [],
      };

      setComments((prev) => [...prev, newComment]);
      setActiveCommentId(commentId);
      setShowCommentsSidebar(true);
      setIsDirty(true);
      setIsCommentModalOpen(false);
      setCommentInputText("");
    };

    const handleToggleResolveComment = (commentId: string) => {
      setComments((prev) =>
        prev.map((c) => (c.id === commentId ? { ...c, isResolved: !c.isResolved } : c))
      );
      setIsDirty(true);
    };

    const handleAddCommentReply = (commentId: string) => {
      const replyText = replyInputMap[commentId];
      if (!replyText || !replyText.trim()) return;

      const newReply: CommentReply = {
        id: "rpl_" + Date.now(),
        author: currentUser,
        date: new Date().toISOString(),
        text: replyText,
      };

      setComments((prev) =>
        prev.map((c) =>
          c.id === commentId
            ? { ...c, replies: [...(c.replies || []), newReply] }
            : c
        )
      );
      setReplyInputMap((prev) => ({ ...prev, [commentId]: "" }));
      setIsDirty(true);
    };

    const handleDeleteComment = (commentId: string) => {
      const editor = editorRef.current;
      if (editor) {
        const doc = editor.getDoc();
        const mark = doc.querySelector(`mark.doc-comment[data-comment-id="${commentId}"]`);
        if (mark) {
          editor.dom.remove(mark, true);
        }
      }
      setComments((prev) => prev.filter((c) => c.id !== commentId));
      if (activeCommentId === commentId) setActiveCommentId(null);
      setIsDirty(true);
    };

    const handleSelectComment = (commentId: string) => {
      setActiveCommentId(commentId);
      const editor = editorRef.current;
      if (!editor) return;

      const doc = editor.getDoc();
      const mark = doc.querySelector(`mark.doc-comment[data-comment-id="${commentId}"]`);
      if (mark) {
        editor.selection.select(mark);
        mark.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    };

    // Combine custom CSS with A4 Word Document Styling
    const wordPageStyle = `
      html {
        background-color: #f1f5f9 !important;
        padding: 16px !important;
        margin: 0 !important;
        box-sizing: border-box !important;
      }
      body, body.mce-content-body {
        background-color: #ffffff !important;
        display: block !important;
        flex-direction: column !important;
        max-width: 816px !important;
        width: 100% !important;
        min-height: calc(100vh - 32px) !important;
        padding: 32px 40px !important;
        box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.1), 0 8px 10px -6px rgba(0, 0, 0, 0.05) !important;
        border: 1px solid #cbd5e1 !important;
        box-sizing: border-box !important;
        margin: 0 auto !important;
        font-family: 'Inter', -apple-system, sans-serif !important;
      }
      ins, ins.tc-insert, span.tc-insert, .tc-insert, [data-xml-tag="insert"], [data-xml-tag="tc-insert"] {
        background-color: #dcfce7 !important;
        color: #15803d !important;
        text-decoration: underline !important;
        text-decoration-color: #16a34a !important;
        padding: 0 2px !important;
        border-radius: 2px !important;
        display: inline !important;
      }
      del, del.tc-delete, span.tc-delete, .tc-delete, [data-xml-tag="delete"], [data-xml-tag="tc-delete"] {
        background-color: #fee2e2 !important;
        color: #b91c1c !important;
        text-decoration: line-through !important;
        text-decoration-color: #dc2626 !important;
        padding: 0 2px !important;
        border-radius: 2px !important;
        display: inline !important;
      }
      /* one colour per author (tools fixed, people from a palette); set by colourTrackedChanges */
      ${TC_AUTHOR_CSS}
      mark.doc-comment {
        background-color: #fef08a !important;
        color: #854d0e !important;
        border-bottom: 2px solid #eab308 !important;
        padding: 2px 4px !important;
        border-radius: 3px !important;
        cursor: pointer !important;
        position: relative !important;
        display: inline !important;
      }
      mark.doc-comment::after {
        content: " 💬 " attr(data-comment) !important;
        font-family: system-ui, -apple-system, sans-serif !important;
        font-style: normal !important;
        font-weight: 500 !important;
        font-size: 11px !important;
        background: #1e293b !important;
        color: #f8fafc !important;
        padding: 2px 8px !important;
        border-radius: 12px !important;
        margin-left: 6px !important;
        display: inline-inline-flex !important;
        align-items: center !important;
        gap: 4px !important;
        box-shadow: 0 2px 6px rgba(0, 0, 0, 0.15) !important;
        vertical-align: middle !important;
        border: 1px solid #475569 !important;
        max-width: 240px !important;
        white-space: nowrap !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
        cursor: pointer !important;
        user-select: none !important;
      }
      mark.doc-comment:hover {
        background-color: #fde047 !important;
      }
      mark.doc-comment:hover::after {
        background-color: #2563eb !important;
        color: #ffffff !important;
        border-color: #3b82f6 !important;
        box-shadow: 0 4px 12px rgba(37, 99, 235, 0.3) !important;
        max-width: 400px !important;
      }
      /* Author Queries (AQ) Proof Styling */
      mark.aq-target {
        background-color: #e0f2fe !important;
        color: #0c4a6e !important;
        border-bottom: 2px solid #0284c7 !important;
        padding: 1px 4px !important;
        border-radius: 3px !important;
        cursor: pointer !important;
        display: inline !important;
      }
      mark.aq-target::after {
        content: " 💬 AQ" !important;
        font-family: system-ui, -apple-system, sans-serif !important;
        font-style: normal !important;
        font-weight: 700 !important;
        font-size: 10px !important;
        background: #0284c7 !important;
        color: #ffffff !important;
        padding: 1px 6px !important;
        border-radius: 10px !important;
        margin-left: 4px !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 2px !important;
        box-shadow: 0 1px 4px rgba(2, 132, 199, 0.25) !important;
        vertical-align: middle !important;
        border: 1px solid #0369a1 !important;
        cursor: pointer !important;
        user-select: none !important;
      }
      mark.aq-target:hover {
        background-color: #bae6fd !important;
      }
      mark.aq-target:hover::after {
        background-color: #0369a1 !important;
      }
      /* Ensure inline XML citation sub-elements render inline according to Proof idGeneratedStyles.css */
      div[data-xml-tag="edition"],
      div[data-xml-tag="publisher-name"],
      div[data-xml-tag="publisher-loc"],
      div[data-xml-tag="month"],
      div[data-xml-tag="year"],
      div[data-xml-tag="surname"],
      div[data-xml-tag="given-names"],
      div[data-xml-tag="collab"],
      div[data-xml-tag="comment"],
      div[data-xml-tag="volume"],
      div[data-xml-tag="issue"],
      div[data-xml-tag="fpage"],
      div[data-xml-tag="lpage"],
      span[data-xml-tag]:not([data-xml-tag="cell"]):not([data-xml-tag="table"]):not([data-xml-tag="tr"]):not([data-xml-tag="td"]):not([data-xml-tag="th"]):not([data-xml-tag="table-wrap"]):not([data-xml-tag="author-queries"]):not([aid\\:pstyle*="AQ"]):not([aid\\:pstyle*="aq"]) {
        display: inline !important;
        margin: 0 !important;
        padding: 0 !important;
      }

      /* ==========================================================================
         Author Queries (AQ) Section & Item Block Formatting
         ========================================================================== */
      span[data-xml-tag="author-queries"],
      div[data-xml-tag="author-queries"],
      [data-xml-tag="author-queries"],
      [aid\\:pstyle="AQ_Head"],
      [aid\\:pstyle*="AQ_Head"] {
        display: block !important;
        margin-top: 2rem !important;
        margin-bottom: 2rem !important;
        padding: 1.25rem 1.5rem !important;
        background-color: #f8fafc !important;
        border: 1px solid #e2e8f0 !important;
        border-left: 5px solid #0284c7 !important;
        border-radius: 8px !important;
        box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.04) !important;
        clear: both !important;
        box-sizing: border-box !important;
        width: 100% !important;
        font-family: inherit !important;
        font-weight: 700 !important;
        color: #0f172a !important;
      }

      span[aid\\:pstyle*="AQ_Caption"],
      span[aid\\:pstyle*="AQ_Text"],
      span[aid\\:pstyle="AQ_Caption"],
      div[aid\\:pstyle*="AQ_Caption"],
      p[aid\\:pstyle*="AQ_Caption"],
      [data-xml-tag="author-queries"] span[aid\\:pstyle*="AQ_Caption"],
      [data-xml-tag="author-queries"] span[data-xml-tag="x"] {
        display: block !important;
        margin-top: 0.75rem !important;
        margin-bottom: 0.75rem !important;
        padding: 0.6rem 0.85rem !important;
        background-color: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 6px !important;
        line-height: 1.6 !important;
        color: #1e293b !important;
        font-size: 0.92rem !important;
        font-weight: 400 !important;
        clear: both !important;
      }

      span[aid\\:pstyle*="AQ_Caption"] span[aid\\:cstyle="bold"],
      span[aid\\:pstyle*="AQ_Caption"] strong,
      span[aid\\:pstyle*="AQ_Caption"] b,
      [data-xml-tag="author-queries"] span[aid\\:cstyle="bold"] {
        display: inline !important;
        font-weight: 700 !important;
        color: #0369a1 !important;
        margin-right: 0.4rem !important;
      }
      /* Visual styling for character formatting tags & classes */
      b, strong, .bold, .Bold, [data-xml-tag="bold"], [data-xml-tag="Bold"], span.bold,
      .bolditalic, .bolditalics, .boldsuperscript, .boldsubscript, .bolditalicsuperscript, .bolditalicsubscript,
      [data-name="bolditalic"], [data-name="bolditalics"], [data-name="boldsuperscript"], [data-name="boldsubscript"], [data-name="bolditalicsuperscript"], [data-name="bolditalicsubscript"] {
        font-weight: 700 !important;
      }
      i, em, .italic, .Italic, [data-xml-tag="italic"], [data-xml-tag="Italic"], span.italic,
      .bolditalic, .bolditalics, .italicsuperscript, .italicsubscript, .bolditalicsuperscript, .bolditalicsubscript,
      [data-name="bolditalic"], [data-name="bolditalics"], [data-name="italicsuperscript"], [data-name="italicsubscript"], [data-name="bolditalicsuperscript"], [data-name="bolditalicsubscript"] {
        font-style: italic !important;
      }
      u, .underline, .Underline, [data-xml-tag="underline"], [data-xml-tag="Underline"], span.underline {
        text-decoration: underline !important;
      }
      s, strike, .strikethrough, [data-xml-tag="strikethrough"], span.strikethrough {
        text-decoration: line-through !important;
      }
      sub, .sub, [data-xml-tag="sub"], [data-name="subscript"], span.sub,
      .boldsubscript, .italicsubscript, .bolditalicsubscript,
      [data-name="boldsubscript"], [data-name="italicsubscript"], [data-name="bolditalicsubscript"] {
        vertical-align: sub !important;
        font-size: 0.75em !important;
      }
      sup, .sup, [data-xml-tag="sup"], [data-name="superscript"], span.sup,
      .boldsuperscript, .italicsuperscript, .bolditalicsuperscript,
      [data-name="boldsuperscript"], [data-name="italicsuperscript"], [data-name="bolditalicsuperscript"] {
        vertical-align: super !important;
        font-size: 0.75em !important;
      }
      .smallcaps, [data-xml-tag="smallcaps"], span.smallcaps {
        font-variant: small-caps !important;
      }

      /* ==========================================================================
         Table & Cell Layout Styles (Standard HTML & Adobe InDesign XML Tables)
         ========================================================================== */
      table-wrap,
      [data-xml-tag="table-wrap"],
      .table-wrap,
      .TableWrap {
        display: block !important;
        margin: 1.5rem 0 !important;
        padding: 1rem !important;
        background: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 8px !important;
        box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.05) !important;
        clear: both !important;
        box-sizing: border-box !important;
        width: 100% !important;
      }
      table-wrap > [data-xml-tag="label"],
      table-wrap > [data-xml-tag="caption"],
      [data-xml-tag="table-wrap"] > [data-xml-tag="label"],
      [data-xml-tag="table-wrap"] > [data-xml-tag="caption"] {
        display: block !important;
        margin-bottom: 0.5rem !important;
      }

      /* Standard HTML Table Layout */
      table,
      [data-xml-tag="table"],
      [aid\\:table="table"] {
        display: table !important;
        width: 100% !important;
        max-width: 100% !important;
        border-collapse: collapse !important;
        border-spacing: 0 !important;
        margin: 1.5rem 0 !important;
        border: 1px solid #94a3b8 !important;
        background-color: #ffffff !important;
        box-sizing: border-box !important;
        table-layout: auto !important;
      }

      thead, [data-xml-tag="thead"] { display: table-header-group !important; width: 100% !important; }
      tbody, [data-xml-tag="tbody"] { display: table-row-group !important; width: 100% !important; }
      tfoot, [data-xml-tag="tfoot"] { display: table-footer-group !important; width: 100% !important; }

      tr,
      [data-xml-tag="tr"],
      [aid\\:table="row"] {
        display: table-row !important;
        width: 100% !important;
      }

      th,
      td,
      [data-xml-tag="th"],
      [data-xml-tag="td"],
      span[data-xml-tag="cell"],
      div[data-xml-tag="cell"],
      [aid\\:table="cell"],
      [data-xml-tag="cell"] {
        display: table-cell !important;
        border: 1px solid #cbd5e1 !important;
        padding: 10px 14px !important;
        vertical-align: top !important;
        font-size: 13px !important;
        line-height: 1.5 !important;
        background-color: #ffffff !important;
        color: #0f172a !important;
        box-sizing: border-box !important;
        max-width: none !important;
        float: none !important;
        word-break: break-word !important;
      }

      th,
      [data-xml-tag="th"],
      span[data-xml-tag="cell"][aid5\\:cellstyle*="Head"],
      div[data-xml-tag="cell"][aid5\\:cellstyle*="Head"],
      [aid\\:table="cell"][aid5\\:cellstyle*="Head"],
      [aid\\:theader] {
        background-color: #1e293b !important;
        color: #ffffff !important;
        font-weight: 700 !important;
        text-align: left !important;
      }

      th p,
      [data-xml-tag="th"] p,
      span[data-xml-tag="cell"][aid5\\:cellstyle*="Head"] p,
      div[data-xml-tag="cell"][aid5\\:cellstyle*="Head"] p,
      [aid\\:table="cell"][aid5\\:cellstyle*="Head"] p,
      [aid\\:theader] p {
        color: #ffffff !important;
        font-weight: 700 !important;
      }

      /* Force single-column block flow for non-table elements inside TinyMCE body */
      body.mce-content-body,
      body.mce-content-body * {
        column-count: auto !important;
        column-width: auto !important;
        columns: auto !important;
      }
      body.mce-content-body div:not([data-xml-tag="cell"]):not([data-xml-tag="table"]):not([data-xml-tag="tr"]):not([data-xml-tag="td"]):not([data-xml-tag="th"]),
      body.mce-content-body section,
      body.mce-content-body article,
      body.mce-content-body main,
      body.mce-content-body [class*="_idGen"]:not(table):not(tr):not(td):not(th):not(span),
      body.mce-content-body [class*="Object"]:not(table):not(tr):not(td):not(th):not(span),
      body.mce-content-body [class*="Basic-Text-Frame"] {
        display: block !important;
        width: 100% !important;
        max-width: 100% !important;
        float: none !important;
        position: static !important;
        clear: both !important;
        box-sizing: border-box !important;
        margin-left: 0 !important;
        margin-right: 0 !important;
      }
      body.mce-content-body p {
        display: block;
        max-width: 100%;
        float: none !important;
        position: static !important;
        box-sizing: border-box;
      }
    `;

    return (
      <div className="flex flex-col h-full bg-slate-900 border border-slate-700/60 rounded-lg overflow-hidden shadow-2xl">
        {/* MS Word Top Header Bar */}
        <div className="flex items-center justify-between px-4 h-12 bg-slate-950 border-b border-slate-800 flex-shrink-0 select-none">
          <div className="flex items-center gap-3">
            <div className="w-6 h-6 bg-blue-600 text-white rounded flex items-center justify-center font-bold text-xs">
              W
            </div>
            <span className="text-xs font-semibold text-slate-200 truncate max-w-xs">
              {documentTitle ?? "Edit Document"}
            </span>
            {isDirty ? (
              <span className="text-[10px] bg-amber-500/10 text-amber-400 px-2 py-0.5 rounded font-medium border border-amber-500/20">
                Unsaved Changes
              </span>
            ) : savedAt ? (
              <div className="flex items-center gap-1.5 text-[10px] text-emerald-400">
                <CheckCircle2 size={12} />
                <span>Saved at {savedAt.toLocaleTimeString()}</span>
              </div>
            ) : null}
          </div>

          <div className="flex items-center gap-2">
            {/* Quick Track Changes Acceptance Controls */}
            <div className="flex items-center bg-slate-900 border border-slate-800 rounded p-0.5">
              <button
                onClick={acceptCurrentChange}
                title="Accept — changes in the selected text (or the change at the cursor)"
                className="p-1 hover:bg-slate-800 text-emerald-400 rounded transition-colors"
              >
                <Check className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={rejectCurrentChange}
                title="Reject — changes in the selected text (or the change at the cursor)"
                className="p-1 hover:bg-slate-800 text-rose-400 rounded transition-colors"
              >
                <X className="w-3.5 h-3.5" />
              </button>
              <div className="w-[1px] h-4 bg-slate-800 mx-1" />
              <button
                onClick={acceptAllChanges}
                title="Accept All Revisions"
                className="px-2 py-0.5 text-[10px] font-semibold hover:bg-emerald-950 text-emerald-400 rounded transition-colors flex items-center gap-1"
              >
                <CheckCheck className="w-3.5 h-3.5" />
                Accept All
              </button>
              <button
                onClick={rejectAllChanges}
                title="Reject All Revisions"
                className="px-2 py-0.5 text-[10px] font-semibold hover:bg-rose-950 text-rose-400 rounded transition-colors flex items-center gap-1"
              >
                <XCircle className="w-3.5 h-3.5" />
                Reject All
              </button>
            </div>

            {/* Track Changes Toggle */}
            <button
              onClick={() => {
                const next = !tcEnabled;
                setTcEnabled(next);
                onTrackChangesToggle?.(next);
              }}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-semibold border transition-all ${
                tcEnabled
                  ? "bg-emerald-600/10 border-emerald-500/30 text-emerald-400 font-bold"
                  : "bg-slate-900 border-slate-800 text-slate-400 hover:bg-slate-800"
              }`}
            >
              Track Changes: {tcEnabled ? "ON" : "OFF"}
            </button>

            {/* Toggle Comments Sidebar */}
            <button
              onClick={() => setShowCommentsSidebar(!showCommentsSidebar)}
              className={`p-1.5 rounded border transition-all ${
                showCommentsSidebar
                  ? "bg-blue-600/10 border-blue-500/30 text-blue-400"
                  : "bg-slate-900 border-slate-800 text-slate-400 hover:bg-slate-800"
              }`}
              title="Toggle Comments Panel"
            >
              {showCommentsSidebar ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}
            </button>

            {/* Separate Show Updated XML & Show PDF Proof Buttons */}
            {onShowUpdatedXml && (
              <button
                onClick={onShowUpdatedXml}
                disabled={isConvertingXml}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-semibold border transition-all ${
                  leftViewMode === 'xml'
                    ? "bg-purple-950/80 border-purple-500/50 text-purple-300 font-bold hover:bg-purple-900/80"
                    : "bg-slate-900 border-slate-800 text-slate-300 hover:bg-slate-800"
                }`}
                title="Convert XHTML and show updated manuscript XML"
              >
                {isConvertingXml ? <Loader2 className="w-3.5 h-3.5 animate-spin text-purple-400" /> : <FileText className="w-3.5 h-3.5 text-purple-400" />}
                <span>Show Updated XML</span>
              </button>
            )}

            {onShowPdfProof && (
              <button
                onClick={onShowPdfProof}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-semibold border transition-all ${
                  leftViewMode === 'pdf'
                    ? "bg-blue-950/80 border-blue-500/50 text-blue-300 font-bold hover:bg-blue-900/80"
                    : "bg-slate-900 border-slate-800 text-slate-300 hover:bg-slate-800"
                }`}
                title="Switch left view to PDF proof"
              >
                <FileText className="w-3.5 h-3.5 text-blue-400" />
                <span>Show PDF Proof</span>
              </button>
            )}

            {/* Save Button */}
            <Button
              onClick={handleSaveClick}
              disabled={isSaving || readOnly}
              size="sm"
              className="bg-blue-600 hover:bg-blue-500 text-white font-bold flex items-center gap-1.5 px-3"
            >
              {isSaving ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Saving...
                </>
              ) : (
                <>
                  <Save className="w-3.5 h-3.5" />
                  {saveLabel}
                </>
              )}
            </Button>
          </div>
        </div>

        {/* Editor Main Body */}
        <div className="flex-1 flex overflow-hidden bg-slate-900">
          {/* TinyMCE Editor Viewport */}
          <div className="flex-1 overflow-hidden relative">
            <Editor
              tinymceScriptSrc="https://cdn.jsdelivr.net/npm/tinymce@6/tinymce.min.js"
              disabled={readOnly}
              onInit={(_evt, editor) => {
                editorRef.current = editor;
                injectCustomCssIntoEditor(editor, customCssRef.current);
              }}
              value={content}
              onEditorChange={(newVal) => {
                setContent(newVal);
                setIsDirty(true);
                onContentChange?.();
              }}
              init={{
                height: height,
                menubar: "file edit view insert format tools table comments help",
                branding: false,
                promotion: false,
                statusbar: true,
                resize: true,
                plugins: [
                  "advlist", "autolink", "lists", "link", "image", "charmap", "preview",
                  "anchor", "searchreplace", "visualblocks", "code", "fullscreen",
                  "insertdatetime", "media", "table", "wordcount", "help", "nonbreaking",
                  "pagebreak", "emoticons", "quickbars"
                ],
                toolbar: [
                  "undo redo | styles blocks fontfamily fontsize | bold italic underline strikethrough | forecolor backcolor | alignleft aligncenter alignright alignjustify",
                  "subscript superscript | addcomment showcomments | bullist numlist outdent indent | table link image media emoticons charmap hr pagebreak nonbreaking anchor insertdatetime | code fullscreen preview searchreplace visualblocks wordcount"
                ],
                quickbars_selection_toolbar: "bold italic underline | addcomment quicklink h2 h3 blockquote",
                quickbars_insert_toolbar: "quickimage quicktable media hr",
                contextmenu: "link table addcomment",
                skin: "oxide",
                content_style: wordPageStyle,
                valid_elements: "*[*]",
                extended_valid_elements: "*[*]",
                valid_children: "*[*]",
                custom_elements: "*",
                verify_html: false,
                schema: "html5",
                forced_root_block: "p",
                paste_postprocess: (_plugin: any, args: any) => {
                  if (args && args.node) {
                    try {
                      // Remove MS Office o:p elements
                      const oNodes = args.node.querySelectorAll("o\\:p, op, o");
                      oNodes.forEach((n: any) => n.remove());

                      // Ensure pasted <p> elements have data-xml-tag="p"
                      const pNodes = args.node.querySelectorAll("p");
                      pNodes.forEach((p: any) => {
                        if (!p.getAttribute("data-xml-tag")) {
                          p.setAttribute("data-xml-tag", "p");
                        }
                        p.removeAttribute("align");
                      });

                      // Normalize pasted <b>, <strong>, <i>, <em>, <sup>, <sub> into standardized format spans
                      const pasteTagMap: Record<string, { cls: string; xmlTag: string; dataName: string }> = {
                        b: { cls: "bold", xmlTag: "bold", dataName: "bold" },
                        strong: { cls: "bold", xmlTag: "bold", dataName: "bold" },
                        i: { cls: "italic", xmlTag: "italic", dataName: "italic" },
                        em: { cls: "italic", xmlTag: "italic", dataName: "italic" },
                        sup: { cls: "sup", xmlTag: "sup", dataName: "superscript" },
                        sub: { cls: "sub", xmlTag: "sub", dataName: "subscript" },
                      };
                      const rawInlineNodes = Array.from(args.node.querySelectorAll("b, strong, i, em, sup, sub"));
                      rawInlineNodes.forEach((el: any) => {
                        if (el.getAttribute?.("data-xml-tag") || el.getAttribute?.("data-run")) return;
                        const spec = pasteTagMap[el.tagName.toLowerCase()];
                        if (!spec || !el.parentNode) return;
                        const span = args.node.ownerDocument.createElement("span");
                        span.setAttribute("class", spec.cls);
                        span.setAttribute("data-xml-tag", spec.xmlTag);
                        span.setAttribute("data-name", spec.dataName);
                        while (el.firstChild) {
                          span.appendChild(el.firstChild);
                        }
                        el.parentNode.replaceChild(span, el);
                      });
                    } catch (err) {
                      console.error("Error in paste_postprocess:", err);
                    }
                  }
                },
                allow_conditional_comments: true,
                entity_encoding: "raw",
                formats: {
                  bold: { inline: "span", classes: "bold", attributes: { "data-xml-tag": "bold", "data-name": "bold" }, exact: true },
                  italic: { inline: "span", classes: "italic", attributes: { "data-xml-tag": "italic", "data-name": "italic" }, exact: true },
                  underline: { inline: "span", classes: "underline", attributes: { "data-xml-tag": "underline" }, exact: true },
                  strikethrough: { inline: "span", classes: "strikethrough", attributes: { "data-xml-tag": "strikethrough" }, exact: true },
                  subscript: { inline: "span", classes: "sub", attributes: { "data-xml-tag": "sub", "data-name": "subscript" }, exact: true },
                  superscript: { inline: "span", classes: "sup", attributes: { "data-xml-tag": "sup", "data-name": "superscript" }, exact: true },
                },
                style_formats: [
                  {
                    title: "Paragraph Styles",
                    items: [
                      { title: "First Line Indent (Para-FL)", block: "p", classes: "Para-FL", attributes: { "data-xml-tag": "para" } },
                      { title: "Block Paragraph (Para-BL)", block: "p", classes: "Para-BL", attributes: { "data-xml-tag": "para" } },
                      { title: "Heading 1 (Head1)", block: "h1", classes: "Head1", attributes: { "data-xml-tag": "head1" } },
                      { title: "Heading 2 (Head2)", block: "h2", classes: "Head2", attributes: { "data-xml-tag": "head2" } },
                      { title: "Heading 3 (Head3)", block: "h3", classes: "Head3", attributes: { "data-xml-tag": "head3" } },
                      { title: "Heading 4 (Head4)", block: "h4", classes: "Head4", attributes: { "data-xml-tag": "head4" } },
                      { title: "Reference (Ref)", block: "p", classes: "Ref", attributes: { "data-xml-tag": "ref" } },
                      { title: "Extract Quote", block: "p", classes: "Extract", attributes: { "data-xml-tag": "extract" } },
                      { title: "Abstract", block: "p", classes: "Abstract", attributes: { "data-xml-tag": "abstract" } },
                      { title: "Keywords", block: "p", classes: "Keywords", attributes: { "data-xml-tag": "keywords" } },
                      { title: "Caption", block: "p", classes: "Caption", attributes: { "data-xml-tag": "caption" } },
                      { title: "Section Title", block: "p", classes: "Section-Title", attributes: { "data-xml-tag": "section-title" } },
                    ],
                  },
                  {
                    title: "Character Styles",
                    items: [
                      { title: "Bold", inline: "span", classes: "bold", attributes: { "data-xml-tag": "bold", "data-name": "bold" } },
                      { title: "Italic", inline: "span", classes: "italic", attributes: { "data-xml-tag": "italic", "data-name": "italic" } },
                      { title: "Bold Italic", inline: "span", classes: "bolditalic", attributes: { "data-xml-tag": "bolditalic", "data-name": "bolditalic" } },
                      { title: "Subscript", inline: "span", classes: "sub", attributes: { "data-xml-tag": "sub", "data-name": "subscript" } },
                      { title: "Superscript", inline: "span", classes: "sup", attributes: { "data-xml-tag": "sup", "data-name": "superscript" } },
                      { title: "Bold Superscript", inline: "span", classes: "boldsuperscript", attributes: { "data-xml-tag": "boldsuperscript", "data-name": "boldsuperscript" } },
                      { title: "Bold Subscript", inline: "span", classes: "boldsubscript", attributes: { "data-xml-tag": "boldsubscript", "data-name": "boldsubscript" } },
                      { title: "Italic Superscript", inline: "span", classes: "italicsuperscript", attributes: { "data-xml-tag": "italicsuperscript", "data-name": "italicsuperscript" } },
                      { title: "Italic Subscript", inline: "span", classes: "italicsubscript", attributes: { "data-xml-tag": "italicsubscript", "data-name": "italicsubscript" } },
                      { title: "Bold Italic Superscript", inline: "span", classes: "bolditalicsuperscript", attributes: { "data-xml-tag": "bolditalicsuperscript", "data-name": "bolditalicsuperscript" } },
                      { title: "Bold Italic Subscript", inline: "span", classes: "bolditalicsubscript", attributes: { "data-xml-tag": "bolditalicsubscript", "data-name": "bolditalicsubscript" } },
                      { title: "Small Caps", inline: "span", classes: "smallcaps", attributes: { "data-xml-tag": "smallcaps" } },
                      { title: "Emphasis", inline: "span", classes: "emphasis", attributes: { "data-xml-tag": "emphasis" } },
                      { title: "Cross Ref (xref)", inline: "span", classes: "xref", attributes: { "data-xml-tag": "xref" } },
                      { title: "Link / URL (uri)", inline: "span", classes: "uri", attributes: { "data-xml-tag": "uri" } },
                      { title: "Surname", inline: "span", classes: "surname", attributes: { "data-xml-tag": "surname" } },
                      { title: "Given Names", inline: "span", classes: "given-names", attributes: { "data-xml-tag": "given-names" } },
                      { title: "Edition", inline: "span", classes: "edition", attributes: { "data-xml-tag": "edition" } },
                      { title: "Publisher Name", inline: "span", classes: "publisher-name", attributes: { "data-xml-tag": "publisher-name" } },
                      { title: "Publisher Loc", inline: "span", classes: "publisher-loc", attributes: { "data-xml-tag": "publisher-loc" } },
                      { title: "Month", inline: "span", classes: "month", attributes: { "data-xml-tag": "month" } },
                      { title: "Year", inline: "span", classes: "year", attributes: { "data-xml-tag": "year" } },
                      { title: "Volume", inline: "span", classes: "volume", attributes: { "data-xml-tag": "volume" } },
                      { title: "First Page (fpage)", inline: "span", classes: "fpage", attributes: { "data-xml-tag": "fpage" } },
                      { title: "Last Page (lpage)", inline: "span", classes: "lpage", attributes: { "data-xml-tag": "lpage" } },
                    ],
                  },
                ],
                setup: (editor) => {
                  // Inject customCss upon editor initialization
                  editor.on("init", () => {
                    injectCustomCssIntoEditor(editor, customCssRef.current);
                  });

                  // Colour each tracked change by its author (data-tc-c read by TC_AUTHOR_CSS)
                  const colourTrackedChanges = () => {
                    try {
                      (editor.getDoc() as Document | null)?.querySelectorAll("ins[data-author], del[data-author], .tc-insert[data-author], .tc-delete[data-author]")
                        .forEach((el: Element) => {
                          const k = authorColorKey(el.getAttribute("data-author"));
                          if (k && el.getAttribute("data-tc-c") !== k) el.setAttribute("data-tc-c", k);
                        });
                    } catch { /* editor not ready */ }
                  };
                  editor.on("SetContent", colourTrackedChanges);
                  editor.on("NodeChange", colourTrackedChanges);

                  // Collapse nested bold/italic/sup/sub spans when opening TinyMCE Source Code (<>) view,
                  // and expand them back when applying Source Code edits into the live editor.
                  editor.on("GetContent", (e: any) => {
                    if (e?.source_view && typeof e.content === "string") {
                      e.content = normalizeInlineFormatsInHtml(e.content, "collapse");
                    }
                  });
                  editor.on("BeforeSetContent", (e: any) => {
                    if (e?.source_view && typeof e.content === "string") {
                      e.content = normalizeInlineFormatsInHtml(e.content, "expand");
                    }
                  });

                  // Register custom toolbar & context menu Comment buttons
                  editor.ui.registry.addButton("addcomment", {
                    text: "Comment",
                    icon: "comment",
                    tooltip: "Add Comment to Selection",
                    onAction: () => {
                      handleOpenCommentModal();
                    },
                  });

                  editor.ui.registry.addButton("showcomments", {
                    icon: "comment-add",
                    tooltip: "Toggle Comments Panel",
                    onAction: () => {
                      setShowCommentsSidebar((prev) => !prev);
                    },
                  });

                  editor.ui.registry.addMenuItem("addcomment", {
                    text: "Add Comment to Selection",
                    icon: "comment",
                    onAction: () => {
                      handleOpenCommentModal();
                    },
                  });

                  editor.ui.registry.addMenuItem("showcomments", {
                    text: "Toggle Comments Panel",
                    icon: "comment-add",
                    onAction: () => {
                      setShowCommentsSidebar((prev) => !prev);
                    },
                  });

                  // Listen for clicks on comment marks inside editor body
                  editor.on("click", (e) => {
                    const mark = editor.dom.getParent(e.target, "mark.doc-comment");
                    if (mark) {
                      const commentId = mark.getAttribute("data-comment-id");
                      if (commentId) {
                        setActiveCommentId(commentId);
                        setShowCommentsSidebar(true);
                      }
                    }
                  });
                  // Intercept key events for track changes insertion/deletion
                  editor.on("keydown", (e) => {
                    if (!tcEnabledRef.current) return;

                    if (e.key === "Backspace" || e.key === "Delete") {
                      const range = editor.selection.getRng();
                      if (!range.collapsed) {
                        e.preventDefault();
                        const selectedText = editor.selection.getContent({ format: "text" });
                        if (selectedText) {
                          const delHtml = `<span class="tc-delete" data-xml-tag="delete" data-author="${currentUserRef.current}" data-date="${new Date().toISOString()}">${selectedText}</span>`;
                          editor.selection.setContent(delHtml);
                          editor.nodeChanged();
                          editor.undoManager.add();
                          setIsDirty(true);
                        }
                      } else {
                        e.preventDefault();
                        const rng = range.cloneRange();
                        if (e.key === "Backspace") {
                          rng.setStart(rng.startContainer, Math.max(0, rng.startOffset - 1));
                        } else {
                          rng.setEnd(rng.endContainer, Math.min(rng.endContainer.length || 0, rng.endOffset + 1));
                        }
                        editor.selection.setRng(rng);
                        const selectedText = editor.selection.getContent({ format: "text" });
                        if (selectedText) {
                          const delHtml = `<span class="tc-delete" data-xml-tag="delete" data-author="${currentUserRef.current}" data-date="${new Date().toISOString()}">${selectedText}</span>`;
                          editor.selection.setContent(delHtml);
                          editor.selection.collapse(false);
                          editor.nodeChanged();
                          editor.undoManager.add();
                          setIsDirty(true);
                        }
                      }
                    }
                  });

                  editor.on("keypress", (e) => {
                    if (!tcEnabledRef.current) return;

                    if (e.charCode && !e.ctrlKey && !e.metaKey && !e.altKey) {
                      const char = String.fromCharCode(e.charCode);
                      const node = editor.selection.getNode();
                      let parentIns = editor.dom.getParent(node, "ins.tc-insert, span.tc-insert");

                      // Check if cursor is immediately at the end of an insertion span
                      if (!parentIns) {
                        const rng = editor.selection.getRng();
                        if (rng && rng.collapsed) {
                          const container = rng.startContainer;
                          if (container.nodeType === 3) {
                            const p = container.parentNode;
                            if (p && editor.dom.hasClass(p, "tc-insert")) {
                              parentIns = p;
                            }
                          } else if (container.nodeType === 1) {
                            const prevChild = container.childNodes[rng.startOffset - 1];
                            if (prevChild && editor.dom.hasClass(prevChild, "tc-insert")) {
                              parentIns = prevChild;
                            }
                          }
                        }
                      }

                      // If typing continuously inside or at the end of an insertion span by the same author
                      if (parentIns && parentIns.getAttribute("data-author") === currentUserRef.current) {
                        e.preventDefault();
                        const doc = editor.getDoc();
                        const textNode = doc.createTextNode(char);
                        parentIns.appendChild(textNode);

                        // Position cursor at end of text inside the existing span
                        const newRng = doc.createRange();
                        newRng.setStartAfter(textNode);
                        newRng.collapse(true);
                        editor.selection.setRng(newRng);
                        editor.nodeChanged();
                        editor.undoManager.add();
                        setIsDirty(true);
                        return;
                      }

                      // Create a new insertion span and keep cursor INSIDE it
                      e.preventDefault();
                      const doc = editor.getDoc();
                      const insSpan = doc.createElement("span");
                      insSpan.className = "tc-insert";
                      insSpan.setAttribute("data-xml-tag", "insert");
                      insSpan.setAttribute("data-author", currentUserRef.current);
                      insSpan.setAttribute("data-date", new Date().toISOString());
                      insSpan.textContent = char;

                      editor.selection.setNode(insSpan);

                      // Place selection cursor INSIDE the newly created span at the end of the character
                      if (insSpan.firstChild) {
                        const newRng = doc.createRange();
                        newRng.setStart(insSpan.firstChild, insSpan.firstChild.nodeValue?.length || 1);
                        newRng.collapse(true);
                        editor.selection.setRng(newRng);
                      }
                      editor.nodeChanged();
                      editor.undoManager.add();
                      setIsDirty(true);
                    }
                  });
                },
              }}
            />
          </div>

          {/* Right Comments & AQ Callout Cards Side Panel */}
          {showCommentsSidebar && (
            <div className="w-[360px] min-w-[360px] max-w-[360px] flex-shrink-0 bg-slate-50 border-l border-dashed border-slate-300 flex flex-col shadow-lg overflow-hidden">
              <div className="p-3 border-b border-slate-200 flex items-center justify-between bg-white">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-800">
                  <MessageSquare size={15} className="text-sky-600" />
                  <span>Author Queries & Comments</span>
                  <span className="bg-sky-100 text-sky-700 px-2 py-0.5 rounded-full text-[11px] font-bold">
                    {comments.length}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={handleOpenCommentModal}
                    className="text-xs font-semibold bg-sky-600 hover:bg-sky-700 text-white px-2.5 py-1 rounded-md transition-colors flex items-center gap-1 shadow-xs"
                  >
                    + Add Comment
                  </button>
                  <button
                    onClick={() => setShowCommentsSidebar(false)}
                    className="text-slate-400 hover:text-slate-600 p-1 rounded-md hover:bg-slate-100 transition-colors"
                    title="Close Comments Panel"
                  >
                    <X size={16} />
                  </button>
                </div>
              </div>

              {/* Filter Tabs */}
              <div className="flex items-center border-b border-slate-200 px-3 py-1.5 gap-1.5 bg-slate-100/60">
                {(["all", "active", "resolved"] as const).map((filter) => (
                  <button
                    key={filter}
                    onClick={() => setCommentFilter(filter)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold capitalize transition-all ${
                      commentFilter === filter
                        ? "bg-white text-sky-700 shadow-xs border border-slate-200"
                        : "text-slate-500 hover:text-slate-800 hover:bg-slate-200/50"
                    }`}
                  >
                    {filter}
                  </button>
                ))}
              </div>

              <div className="flex-1 overflow-y-auto p-3 space-y-3.5 bg-slate-50">
                {comments.filter(c => commentFilter === "all" ? true : commentFilter === "resolved" ? c.isResolved : !c.isResolved).length === 0 ? (
                  <div className="text-center py-10 text-xs text-slate-500">
                    No {commentFilter !== "all" ? commentFilter : ""} queries or comments found.
                  </div>
                ) : (
                  comments
                    .filter(c => commentFilter === "all" ? true : commentFilter === "resolved" ? c.isResolved : !c.isResolved)
                    .map((comment, index) => {
                      const isAq = comment.author.includes("AQ") || comment.author.includes("Author Query") || comment.id.startsWith("aq_");
                      const aqPillLabel = isAq ? `AQ${index + 1}` : `C${index + 1}`;
                      const isActive = activeCommentId === comment.id;

                      return (
                        <div
                          key={comment.id}
                          onClick={() => handleSelectComment(comment.id)}
                          className={`p-3.5 rounded-xl border transition-all cursor-pointer text-xs space-y-2.5 ${
                            comment.isResolved
                              ? "bg-white/60 border-slate-200 opacity-60"
                              : isActive
                              ? "bg-amber-50/90 border-amber-300 ring-2 ring-amber-400/30 shadow-md"
                              : "bg-white border-slate-200 hover:border-sky-300 shadow-xs hover:shadow"
                          }`}
                        >
                          {/* Card Header with Pill Badge / Avatar & Title */}
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2">
                              {isAq ? (
                                <span className="bg-sky-600 text-white font-bold text-[10px] px-2 py-0.5 rounded-full shadow-xs">
                                  {aqPillLabel}
                                </span>
                              ) : (
                                <div className="w-6 h-6 rounded-full bg-amber-500 text-white font-bold text-[10px] flex items-center justify-center shadow-xs">
                                  {comment.author.substring(0, 2).toUpperCase()}
                                </div>
                              )}
                              <span className="font-bold text-slate-800 text-xs truncate max-w-[170px]">
                                {isAq ? "Author Query" : comment.author}
                              </span>
                            </div>
                            <div className="flex items-center gap-1.5">
                              {comment.isResolved ? (
                                <span className="text-[9px] bg-emerald-100 text-emerald-700 font-bold border border-emerald-200 px-1.5 py-0.5 rounded-md">
                                  Resolved
                                </span>
                              ) : (
                                <span className="text-[10px] text-slate-400">
                                  {new Date(comment.date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                </span>
                              )}
                            </div>
                          </div>

                          {/* Selected Text Preview */}
                          {comment.selectedText && comment.selectedText !== "💬 AQ" && (
                            <div className={`text-[11px] px-2.5 py-1 rounded-md border font-medium italic truncate ${
                              isActive ? "text-amber-900 bg-amber-100/70 border-amber-200" : "text-sky-900 bg-sky-50/80 border-sky-100"
                            }`}>
                              "{comment.selectedText}"
                            </div>
                          )}

                          {/* Query Content Text */}
                          <div className="text-slate-800 text-xs leading-relaxed font-normal">
                            {comment.text}
                          </div>

                          {/* Threaded Replies */}
                          {comment.replies && comment.replies.length > 0 && (
                            <div className="pt-2 border-t border-slate-200/80 space-y-1.5">
                              {comment.replies.map((reply) => (
                                <div key={reply.id} className="bg-white/80 p-2 rounded-md border border-slate-200/80 text-[11px]">
                                  <div className="flex items-center justify-between mb-0.5 text-slate-500">
                                    <span className="font-semibold text-slate-700">{reply.author}</span>
                                    <span className="text-[9px]">{new Date(reply.date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                                  </div>
                                  <div className="text-slate-700">{reply.text}</div>
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Active State Response Area */}
                          {isActive ? (
                            <div className="pt-1 space-y-2" onClick={(e) => e.stopPropagation()}>
                              <textarea
                                placeholder={isAq ? "Follow the chapter title as given here..." : "Comment or mention with @"}
                                value={replyInputMap[comment.id] || ""}
                                onChange={(e) => setReplyInputMap({ ...replyInputMap, [comment.id]: e.target.value })}
                                className="w-full bg-white border border-amber-300 focus:border-blue-500 rounded-lg p-2.5 text-xs text-slate-800 placeholder-slate-400 focus:ring-2 focus:ring-blue-500/20 outline-none resize-none shadow-xs"
                                rows={2}
                              />
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  onClick={() => handleAddCommentReply(comment.id)}
                                  className="bg-sky-600 hover:bg-sky-700 text-white font-semibold text-[11px] px-3 py-1.5 rounded-md shadow-xs transition-colors"
                                >
                                  Save Response
                                </button>
                                <button
                                  onClick={() => handleToggleResolveComment(comment.id)}
                                  className="bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-[11px] px-3 py-1.5 rounded-md shadow-xs transition-colors"
                                >
                                  {comment.isResolved ? "Unresolve AQ" : "Resolve AQ"}
                                </button>
                              </div>
                            </div>
                          ) : (
                            <div className="pt-1 flex items-center justify-between text-slate-400 text-[11px]" onClick={(e) => e.stopPropagation()}>
                              <span className="bg-slate-100 px-2 py-0.5 rounded text-slate-600 font-medium">
                                {comment.replies ? comment.replies.length : 0} replies
                              </span>
                              <span
                                onClick={() => handleSelectComment(comment.id)}
                                className="text-sky-600 font-semibold hover:underline cursor-pointer"
                              >
                                Reply
                              </span>
                            </div>
                          )}
                        </div>
                      );
                    })
                )}
              </div>
            </div>
          )}
        </div>

        {/* Interactive Add Comment Modal Overlay */}
        {isCommentModalOpen && (
          <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
            <div className="bg-slate-900 border border-slate-700/80 rounded-xl shadow-2xl w-full max-w-md overflow-hidden animate-in fade-in zoom-in duration-150">
              <div className="p-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/60">
                <div className="flex items-center gap-2 font-semibold text-sm text-slate-100">
                  <MessageSquare size={16} className="text-blue-400" />
                  <span>Add Comment</span>
                </div>
                <button
                  onClick={() => setIsCommentModalOpen(false)}
                  className="text-slate-400 hover:text-slate-200 p-1 rounded hover:bg-slate-800 transition-colors"
                >
                  <X size={16} />
                </button>
              </div>

              <div className="p-4 space-y-3.5">
                <div>
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider block mb-1">
                    Selected Text Quote
                  </label>
                  <div className="bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-300 italic border-l-4 border-l-blue-500 max-h-24 overflow-y-auto">
                    "{pendingSelectedText}"
                  </div>
                </div>

                <div>
                  <label className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider block mb-1">
                    Your Comment ({currentUser})
                  </label>
                  <textarea
                    autoFocus
                    rows={3}
                    placeholder="Write your review feedback or comment here..."
                    value={commentInputText}
                    onChange={(e) => setCommentInputText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                        handleConfirmAddComment();
                      }
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/30 transition-all resize-none"
                  />
                  <span className="text-[10px] text-slate-500 mt-1 block">
                    Press <kbd className="bg-slate-800 px-1 rounded text-slate-400">Ctrl+Enter</kbd> to submit
                  </span>
                </div>
              </div>

              <div className="p-3.5 border-t border-slate-800 bg-slate-950/40 flex items-center justify-end gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setIsCommentModalOpen(false)}
                  className="text-slate-400 hover:text-slate-200 text-xs"
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  onClick={handleConfirmAddComment}
                  disabled={!commentInputText.trim()}
                  className="bg-blue-600 hover:bg-blue-500 text-white font-bold text-xs px-4"
                >
                  Post Comment
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }
);

import { Node, mergeAttributes } from "@tiptap/core";

export type ImageDisplayMode = "block" | "inline";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    imageNode: {
      insertImage: (options: {
        src: string;
        alt?: string;
        title?: string;
        width?: number | null;
        height?: number | null;
        display?: ImageDisplayMode;
      }) => ReturnType;
    };
  }
}

function parseNumberAttr(value: string | null): number | null {
  if (!value) return null;
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/**
 * Resolve the target `<img>` when ProseMirror matches either `<img>` directly
 * or the backend's `<span class="docx-figure-img"><img .../></span>` wrapper.
 */
function resolveImgAttr(el: HTMLElement, attr: string): string | null {
  const img = el.tagName === "IMG" ? el : el.querySelector("img");
  return img?.getAttribute(attr) ?? el.getAttribute(attr);
}

/**
 * Inline-capable image node so both inline icons and standalone figures stay
 * inside their parent `<p data-bookmark="...">`, `<td>`, `<li>`, or `<ins>`
 * without ProseMirror lifting them out and breaking bookmark / table-cell
 * round-tripping. Visual block centering is driven by `data-display="block"`.
 */
export const ImageNode = Node.create({
  name: "image",
  group: "inline",
  inline: true,
  atom: true,
  draggable: true,
  selectable: true,

  addAttributes() {
    return {
      src: {
        default: "",
        parseHTML: (el) => resolveImgAttr(el, "src") ?? "",
        renderHTML: (attrs) => (attrs.src ? { src: attrs.src } : {}),
      },
      alt: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "alt"),
        renderHTML: (attrs) => (attrs.alt ? { alt: attrs.alt } : {}),
      },
      title: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "title"),
        renderHTML: (attrs) => (attrs.title ? { title: attrs.title } : {}),
      },
      width: {
        default: null,
        parseHTML: (el) => parseNumberAttr(resolveImgAttr(el, "width")),
        renderHTML: (attrs) => (attrs.width ? { width: String(attrs.width) } : {}),
      },
      height: {
        default: null,
        parseHTML: (el) => parseNumberAttr(resolveImgAttr(el, "height")),
        renderHTML: (attrs) => (attrs.height ? { height: String(attrs.height) } : {}),
      },
      drawingId: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-drawing-id"),
        renderHTML: (attrs) =>
          attrs.drawingId ? { "data-drawing-id": attrs.drawingId } : {},
      },
      drawingHash: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-drawing-hash"),
        renderHTML: (attrs) =>
          attrs.drawingHash ? { "data-drawing-hash": attrs.drawingHash } : {},
      },
      embed: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-embed"),
        renderHTML: (attrs) => (attrs.embed ? { "data-embed": attrs.embed } : {}),
      },
      display: {
        default: "block",
        parseHTML: (el) => resolveImgAttr(el, "data-display") || "block",
        renderHTML: (attrs) =>
          attrs.display ? { "data-display": attrs.display } : {},
      },
      sourceFormat: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-source-format"),
        renderHTML: (attrs) =>
          attrs.sourceFormat ? { "data-source-format": attrs.sourceFormat } : {},
      },
      ole: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-ole"),
        renderHTML: (attrs) => (attrs.ole ? { "data-ole": attrs.ole } : {}),
      },
      linkTarget: {
        default: null,
        parseHTML: (el) => resolveImgAttr(el, "data-link-target"),
        renderHTML: (attrs) =>
          attrs.linkTarget ? { "data-link-target": attrs.linkTarget } : {},
      },
    };
  },

  parseHTML() {
    return [
      {
        tag: "span.docx-figure-img",
        priority: 70,
        getAttrs: (element) => {
          if (typeof element === "string") return false;
          return element.querySelector("img[src]") ? {} : false;
        },
      },
      {
        tag: "img[src]",
        priority: 65,
      },
    ];
  },

  renderHTML({ HTMLAttributes }) {
    return ["img", mergeAttributes(HTMLAttributes)];
  },

  addCommands() {
    return {
      insertImage:
        ({ src, alt, title, width, height, display }) =>
        ({ chain }) =>
          chain()
            .insertContent({
              type: this.name,
              attrs: {
                src,
                alt: alt ?? null,
                title: title ?? null,
                width: width ?? null,
                height: height ?? null,
                display: display ?? "block",
              },
            })
            .run(),
    };
  },
});

export function readFileAsDataUrl(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("Failed to read image file"));
    reader.readAsDataURL(file);
  });
}

/**
 * Replace unreachable Word Desktop `file://` / `cid:` image sources in pasted
 * HTML when a single clipboard image binary (`image/*`) is also present.
 */
export function normalizeWordClipboardHtml(html: string, fallbackDataUri: string): {
  html: string;
  replacedCount: number;
} {
  if (!html || !fallbackDataUri) return { html, replacedCount: 0 };
  let replacedCount = 0;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const imgs = Array.from(doc.body.querySelectorAll("img"));
  for (const img of imgs) {
    const src = (img.getAttribute("src") || "").trim();
    if (/^(file:|cid:)/i.test(src)) {
      if (replacedCount === 0) {
        img.setAttribute("src", fallbackDataUri);
        replacedCount += 1;
      }
    }
  }
  return { html: doc.body.innerHTML, replacedCount };
}

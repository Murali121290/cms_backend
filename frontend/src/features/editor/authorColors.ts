/**
 * One colour per tracked-change author (insertions underlined, deletions struck
 * through, both in the author's colour - the way Word shows "By author").
 *
 * Tools get fixed colours; people get one from a separate palette, picked from
 * their name, so the same person has the same colour on every page and in every
 * session and never looks like a tool. The key goes on the mark as data-tc-c;
 * the editors' CSS turns it into the colour (see TC_AUTHOR_CSS).
 */

export const TOOL_COLORS: Record<string, { key: string; color: string; label: string }> = {
  s4c_te: { key: "te", color: "#2563eb", label: "Technical editing tool" },
  s4c_le: { key: "le", color: "#7c3aed", label: "Language editing tool" },
  s4c_tagging: { key: "tag", color: "#0d9488", label: "Structuring / tagging tool" },
  s4c_reference: { key: "ref", color: "#ea580c", label: "Reference tool" },
  "s4c reference converter": { key: "ref", color: "#ea580c", label: "Reference tool" },
};

export const PEOPLE_COLORS = ["#be123c", "#15803d", "#a16207", "#c026d3", "#0369a1", "#4d7c0f", "#9f1239", "#6d28d9"];

function hash(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h;
}

/** The colour key for an author ("te", "le", "tag", "ref", "p0" … "p7"), or "" for none. */
export function authorColorKey(author: string | null | undefined): string {
  const a = (author || "").trim();
  if (!a || a.toLowerCase() === "unknown") return "";
  const tool = TOOL_COLORS[a.toLowerCase()];
  if (tool) return tool.key;
  return `p${hash(a.toLowerCase()) % PEOPLE_COLORS.length}`;
}

const KEY_COLORS: Record<string, string> = {
  te: TOOL_COLORS.s4c_te.color,
  le: TOOL_COLORS.s4c_le.color,
  tag: TOOL_COLORS.s4c_tagging.color,
  ref: TOOL_COLORS.s4c_reference.color,
  ...Object.fromEntries(PEOPLE_COLORS.map((c, i) => [`p${i}`, c])),
};

/** The colour for an author, or null (then the default green / red stays). */
export function authorColor(author: string | null | undefined): string | null {
  const k = authorColorKey(author);
  return k ? KEY_COLORS[k] : null;
}

/** CSS for the editors: an author-coloured mark overrides the default green / red. */
export const TC_AUTHOR_CSS = Object.entries(KEY_COLORS)
  .map(([k, c]) =>
    `ins[data-tc-c="${k}"], .tc-insert[data-tc-c="${k}"], del[data-tc-c="${k}"], .tc-delete[data-tc-c="${k}"] ` +
    `{ color: ${c} !important; text-decoration-color: ${c} !important; }`)
  .join("\n");

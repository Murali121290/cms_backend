/**
 * Shared chapter label formatters for Reports pages & exports.
 * Normalizes complete-book placeholders:
 *   - "00" / "0" -> "Book"
 *   - "Ch 00 - Art" / "Book 00 - Art" -> "Book-Art"
 */
export function formatReportChapter(raw: string | null | undefined): string {
  const s = (raw ?? "").trim();
  if (!s) return "—";
  if (/^0+$/.test(s)) return "Book";
  if (/^(?:ch|book)\s*0+\s*-\s*art$/i.test(s)) return "Book-Art";
  return s;
}

/**
 * Report label that spells out numbered chapters, leaving every other name alone:
 *   - "01" -> "Chapter 01", "12a" -> "Chapter 12a"
 *   - "00" -> "Book", "Ch 00 - Art" -> "Book-Art"
 *   - "Design", "Ch 01 - Art", "Inputs", "Book-Art" -> unchanged
 */
export function formatReportChapterLabel(raw: string | null | undefined): string {
  const base = formatReportChapter(raw);
  return /^\d+[a-z]?$/i.test(base) ? `Chapter ${base}` : base;
}

/**
 * Formats chapter labels in report views that prefix standard chapters with "Chapter ":
 *   - "00" -> "Book"
 *   - "Ch 00 - Art" / "Book 00 - Art" -> "Book-Art"
 *   - "01" -> "Chapter 01"
 */
export function formatReportChapterHeading(
  raw: string | null | undefined,
  allowChapterPrefix = true
): string {
  const base = formatReportChapter(raw);
  if (base === "—" || base === "Book" || base === "Book-Art") return base;
  if (!allowChapterPrefix) return base;
  const low = base.toLowerCase();
  if (base.startsWith("Ch ") || low.includes("design") || low.includes("ce support") || low.includes("art")) {
    return base;
  }
  return `Chapter ${base}`;
}

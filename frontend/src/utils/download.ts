/** Last-resort name; never the browser's generic "download". */
const LAST_RESORT_FILENAME = "file";

function cleanFilename(name: string | null | undefined): string {
  const base = (name ?? "").replace(/\\/g, "/").split("/").pop() ?? "";
  // eslint-disable-next-line no-control-regex
  return base.replace(/[\u0000-\u001f\u007f]/g, "").trim();
}

/**
 * Read the filename from a Content-Disposition header (RFC 6266: `filename*=` wins over
 * `filename=`), falling back to `fallbackFilename` (should be a meaningful name).
 */
export function getDownloadFilename(
  contentDisposition: string | null | undefined,
  fallbackFilename: string,
): string {
  const fallback = cleanFilename(fallbackFilename) || LAST_RESORT_FILENAME;
  if (!contentDisposition) return fallback;

  const extMatch = contentDisposition.match(/filename\*\s*=\s*(?:UTF-8|utf-8)?'[^']*'("?)([^";]+)\1/i);
  if (extMatch?.[2]) {
    try {
      const decoded = cleanFilename(decodeURIComponent(extMatch[2]));
      if (decoded) return decoded;
    } catch {
      /* malformed encoding: try the plain filename */
    }
  }

  const quoted = contentDisposition.match(/(?:^|;)\s*filename\s*=\s*"((?:[^"\\]|\\.)*)"/i);
  const plain = quoted ? quoted[1].replace(/\\(.)/g, "$1") : contentDisposition.match(/(?:^|;)\s*filename\s*=\s*([^;]+)/i)?.[1];
  const name = cleanFilename(plain);
  return name || fallback;
}

/** Save a blob under a meaningful name. A Content-Disposition header, when given, wins. */
export function saveBlob(blob: Blob, filename: string, contentDisposition?: string | null): string {
  const name = getDownloadFilename(contentDisposition, filename);
  const objectUrl = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  // Revoke on the next tick so the browser has started the download.
  window.setTimeout(() => window.URL.revokeObjectURL(objectUrl), 0);
  return name;
}

import type { ChapterFolder } from '@/api/chapterFolders'

/** Left-nav keys without sub-folders: Backup (archived versions) and Converted (pipeline outputs). */
const NO_SUBFOLDER_KEYS = new Set(['backup', 'converted'])

/**
 * Backend category the sub-folders of a left-nav folder belong to, or null when it has no sub-folders.
 * `uploadCategory` is what the page sends as `category` on upload (e.g. "Manuscript", "Final delivery",
 * "template/Common Art" in Design) — folders use the same value, normalized like the backend.
 */
export function folderCategoryForKey(key: string | null | undefined, uploadCategory?: string | null, allowUpload = true): string | null {
  if (!key || NO_SUBFOLDER_KEYS.has(key) || !allowUpload) return null
  const cat = normalizeCategory(uploadCategory || key)
  return cat || null
}

/** Category match as the backend sees it: normalized and case-insensitive. */
export function sameCategory(a: string | null | undefined, b: string | null | undefined): boolean {
  return normalizeCategory(a).toLowerCase() === normalizeCategory(b).toLowerCase()
}

/** Normalize a file's category the way the backend does (Final delivery / misc → Misc, design → InDesign…). */
export function normalizeCategory(category: string | null | undefined): string {
  const c = (category || '').trim().toLowerCase()
  if (['misc', 'final delivery', 'final_delivery', 'miscellaneous'].includes(c)) return 'Misc'
  if (c === 'xml') return 'XML'
  if (c === 'proof') return 'Proof'
  if (c === 'indesign' || c === 'design') return 'InDesign'
  if (c === 'manuscript') return 'Manuscript'
  if (c === 'art') return 'Art'
  if (c === 'art input' || c === 'art_input' || c === 'artinput') return 'Art Input'
  return category || ''
}

const byName = (a: ChapterFolder, b: ChapterFolder) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true })

export function childrenOf(folders: ChapterFolder[], category: string, parentId: number | null): ChapterFolder[] {
  return folders.filter(f => sameCategory(f.category, category) && (f.parent_id ?? null) === parentId).sort(byName)
}

/** Folders from the category top level down to `folderId` (inclusive). Empty for the top level. */
export function folderTrail(folders: ChapterFolder[], folderId: number | null): ChapterFolder[] {
  const byId = new Map(folders.map(f => [f.id, f]))
  const out: ChapterFolder[] = []
  const seen = new Set<number>()
  let cur = folderId != null ? byId.get(folderId) : undefined
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id)
    out.unshift(cur)
    cur = cur.parent_id != null ? byId.get(cur.parent_id) : undefined
  }
  return out
}

/** "Figures › Chapter 1" for a folder ('' for the top level). */
export function folderPathLabel(folders: ChapterFolder[], folderId: number | null | undefined, sep = ' › '): string {
  return folderTrail(folders, folderId ?? null).map(f => f.name).join(sep)
}

/** The folder and everything below it. */
export function descendantIds(folders: ChapterFolder[], folderId: number): Set<number> {
  const out = new Set<number>([folderId])
  let grew = true
  while (grew) {
    grew = false
    for (const f of folders) {
      if (f.parent_id != null && out.has(f.parent_id) && !out.has(f.id)) {
        out.add(f.id)
        grew = true
      }
    }
  }
  return out
}

/** Same rules as the backend (422 otherwise). Returns an error message or null. */
export function validateFolderName(raw: string): string | null {
  const name = raw.trim()
  if (!name) return "Folder name can't be empty."
  if (name.length > 120) return 'Folder name can be at most 120 characters.'
  if (name === '.' || name === '..') return "Folder name can't be '.' or '..'."
  if (/[/\\:*?"<>|]/.test(name)) return 'Folder name can\'t contain any of / \\ : * ? " < > |'
  return null
}

export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** Drag payload type for chapter file rows dropped onto a folder. */
export const FILE_DRAG_TYPE = 'application/x-cms-file-ids'

export function readDraggedFileIds(e: { dataTransfer: DataTransfer | null }): number[] {
  const raw = e.dataTransfer?.getData(FILE_DRAG_TYPE)
  if (!raw) return []
  try {
    const ids = JSON.parse(raw)
    return Array.isArray(ids) ? ids.filter((x): x is number => typeof x === 'number') : []
  } catch {
    return []
  }
}

export function isFileDrag(e: { dataTransfer: DataTransfer | null }): boolean {
  return Array.from(e.dataTransfer?.types ?? []).includes(FILE_DRAG_TYPE)
}

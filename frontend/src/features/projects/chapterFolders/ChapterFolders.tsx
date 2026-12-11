/**
 * Sub-folders inside a chapter's category folders (Manuscript, XML, InDesign, Proof, Final delivery…).
 *
 * - <FolderTree>        left-nav tree under a category (any depth, counts, + / ✎ / 🗑 on hover)
 * - <FolderRows>        folders of the current location in the main panel, with visible Rename / Move / Delete
 * - <FolderBreadcrumb>  "Manuscript › Figures › Chapter 1"
 * - useChapterFolderActions()  dialogs (new / rename / move / delete / move files) + API calls
 *
 * Read-only viewers (canWrite = false) see and open folders but get no write actions and no drop targets.
 */
import { useMemo, useState, type DragEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeftRight, ChevronRight, Folder, FolderOpen, FolderPlus, Loader2, Pencil, Trash2, X } from 'lucide-react'

import {
  createChapterFolder, deleteChapterFolder, moveChapterFiles, updateChapterFolder,
  type ChapterFolder,
} from '@/api/chapterFolders'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import {
  childrenOf, descendantIds, folderPathLabel, folderTrail, isFileDrag, plural, readDraggedFileIds, validateFolderName,
} from './folderUtils'
import { chapterFoldersKey } from './useChapterFoldersQuery'

// ── drop target helper ────────────────────────────────────────────────────────

function useDropTarget(enabled: boolean, onDropIds: (ids: number[]) => void) {
  const [over, setOver] = useState(false)
  if (!enabled) return { over: false, props: {} }
  return {
    over,
    props: {
      onDragOver: (e: DragEvent) => {
        if (!isFileDrag(e)) return
        e.preventDefault()
        e.dataTransfer.dropEffect = 'move'
        if (!over) setOver(true)
      },
      onDragLeave: () => setOver(false),
      onDrop: (e: DragEvent) => {
        setOver(false)
        const ids = readDraggedFileIds(e)
        if (!ids.length) return
        e.preventDefault()
        onDropIds(ids)
      },
    },
  }
}

const contentsLabel = (f: ChapterFolder) => {
  const parts = [plural(f.file_count, 'file')]
  if (f.folder_count) parts.push(plural(f.folder_count, 'folder'))
  return parts.join(' · ')
}

// ── left tree ─────────────────────────────────────────────────────────────────

export interface FolderTreeProps {
  folders: ChapterFolder[]
  category: string
  /** Folder currently open (null = category top level, undefined = this category isn't active). */
  activeFolderId?: number | null
  canWrite: boolean
  onOpen: (folderId: number) => void
  onNewSub: (parentId: number) => void
  onRename: (folder: ChapterFolder) => void
  onDelete: (folder: ChapterFolder) => void
  onDropFiles: (fileIds: number[], folderId: number) => void
}

export function FolderTree(props: FolderTreeProps) {
  const { folders, category, activeFolderId } = props
  const roots = childrenOf(folders, category, null)
  // Expand the trail of the open folder by default.
  const trail = useMemo(() => new Set(folderTrail(folders, activeFolderId ?? null).map(f => f.id)), [folders, activeFolderId])
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  if (!roots.length) return null
  const isOpen = (id: number) => expanded[id] ?? trail.has(id)
  const toggle = (id: number) => setExpanded(s => ({ ...s, [id]: !isOpen(id) }))
  return (
    <ul role="tree" aria-label={`${category} sub-folders`} className="flex flex-col">
      {roots.map(f => <TreeNode key={f.id} folder={f} depth={1} isOpen={isOpen} toggle={toggle} {...props} />)}
    </ul>
  )
}

function TreeNode({ folder, depth, isOpen, toggle, ...p }: FolderTreeProps & {
  folder: ChapterFolder; depth: number; isOpen: (id: number) => boolean; toggle: (id: number) => void
}) {
  const kids = childrenOf(p.folders, p.category, folder.id)
  const open = isOpen(folder.id)
  const active = p.activeFolderId === folder.id
  const drop = useDropTarget(p.canWrite, ids => p.onDropFiles(ids, folder.id))
  const actBtn = 'p-0.5 rounded text-muted hover:text-text hover:bg-card'
  return (
    <li role="treeitem" aria-expanded={kids.length ? open : undefined} aria-selected={active}>
      <div
        {...drop.props}
        className={`group flex items-center gap-1.5 pr-2 py-1.5 border-l-2 transition-colors
          ${active ? 'bg-accent text-primary border-primary font-semibold' : 'text-muted hover:bg-card border-transparent'}
          ${drop.over ? 'ring-1 ring-primary bg-accent/60' : ''}`}
        style={{ paddingLeft: 16 + depth * 12 }}
      >
        {kids.length ? (
          <button type="button" onClick={() => toggle(folder.id)} aria-label={open ? `Collapse ${folder.name}` : `Expand ${folder.name}`}
            className="w-3 text-[9px] text-muted flex-shrink-0">{open ? '▼' : '▶'}</button>
        ) : <span className="w-3 flex-shrink-0" />}
        <button type="button" onClick={() => p.onOpen(folder.id)} title={folder.name}
          className="flex items-center gap-1.5 flex-1 min-w-0 text-left">
          {active ? <FolderOpen size={12} className="flex-shrink-0" /> : <Folder size={12} className="flex-shrink-0" />}
          <span className="text-[11px] truncate">{folder.name}</span>
        </button>
        {p.canWrite && (
          <span className="hidden group-hover:flex group-focus-within:flex items-center gap-0.5 flex-shrink-0">
            <button type="button" className={actBtn} title="New sub-folder" aria-label={`New sub-folder in ${folder.name}`}
              onClick={() => p.onNewSub(folder.id)}><FolderPlus size={11} /></button>
            <button type="button" className={actBtn} title="Rename" aria-label={`Rename ${folder.name}`}
              onClick={() => p.onRename(folder)}><Pencil size={11} /></button>
            <button type="button" className={`${actBtn} hover:text-red-600`} title="Delete" aria-label={`Delete ${folder.name}`}
              onClick={() => p.onDelete(folder)}><Trash2 size={11} /></button>
          </span>
        )}
        {folder.file_count > 0 && (
          <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full leading-none flex-shrink-0 group-hover:hidden
            ${active ? 'bg-primary/10 text-primary' : 'bg-border text-muted'}`} title={contentsLabel(folder)}>{folder.file_count}</span>
        )}
      </div>
      {kids.length > 0 && open && (
        <ul role="group" className="flex flex-col">
          {kids.map(k => <TreeNode key={k.id} folder={k} depth={depth + 1} isOpen={isOpen} toggle={toggle} {...p} />)}
        </ul>
      )}
    </li>
  )
}

// ── main panel: breadcrumb + folder rows ─────────────────────────────────────

export function FolderBreadcrumb({ folders, categoryLabel, folderId, onOpen, canWrite, onDropFiles, icon }: {
  folders: ChapterFolder[]
  categoryLabel: string
  folderId: number | null
  onOpen: (folderId: number | null) => void
  canWrite: boolean
  onDropFiles: (fileIds: number[], folderId: number | null) => void
  icon?: ReactNode
}) {
  const trail = folderTrail(folders, folderId)
  const segments: { id: number | null; label: string }[] = [{ id: null, label: categoryLabel }, ...trail.map(f => ({ id: f.id, label: f.name }))]
  return (
    <nav aria-label="Folder path" className="flex items-center gap-1 min-w-0">
      {icon}
      {segments.map((s, i) => (
        <BreadcrumbSegment key={s.id ?? 'root'} label={s.label} last={i === segments.length - 1}
          onClick={() => onOpen(s.id)} canDrop={canWrite && i < segments.length - 1}
          onDropIds={ids => onDropFiles(ids, s.id)} first={i === 0} />
      ))}
    </nav>
  )
}

function BreadcrumbSegment({ label, last, first, onClick, canDrop, onDropIds }: {
  label: string; last: boolean; first: boolean; onClick: () => void; canDrop: boolean; onDropIds: (ids: number[]) => void
}) {
  const drop = useDropTarget(canDrop, onDropIds)
  return (
    <>
      {!first && <ChevronRight size={11} className="text-muted flex-shrink-0 opacity-60" />}
      {last ? (
        <span className="text-xs font-semibold text-text truncate" aria-current="page">{label}</span>
      ) : (
        <button type="button" {...drop.props} onClick={onClick}
          className={`text-xs font-semibold text-muted hover:text-primary hover:underline truncate rounded px-0.5 ${drop.over ? 'ring-1 ring-primary bg-accent/60' : ''}`}>
          {label}
        </button>
      )}
    </>
  )
}

export interface FolderRowsProps {
  folders: ChapterFolder[]
  canWrite: boolean
  onOpen: (folderId: number) => void
  onRename: (folder: ChapterFolder) => void
  onMove: (folder: ChapterFolder) => void
  onDelete: (folder: ChapterFolder) => void
  onDropFiles: (fileIds: number[], folderId: number) => void
}

/** Folders of the current location, listed before the files. Actions are always visible (no hidden menu). */
export function FolderRows({ folders, ...p }: FolderRowsProps) {
  if (!folders.length) return null
  return (
    <ul aria-label="Folders" className="border-b border-border divide-y divide-border/60">
      {folders.map(f => <FolderRow key={f.id} folder={f} {...p} />)}
    </ul>
  )
}

function FolderRow({ folder, canWrite, onOpen, onRename, onMove, onDelete, onDropFiles }: Omit<FolderRowsProps, 'folders'> & { folder: ChapterFolder }) {
  const drop = useDropTarget(canWrite, ids => onDropFiles(ids, folder.id))
  const btn = 'inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium border border-border text-muted hover:text-text hover:bg-surface transition-colors'
  return (
    <li
      {...drop.props}
      onDoubleClick={() => onOpen(folder.id)}
      className={`flex items-center gap-2 px-4 py-2 text-xs hover:bg-accent/30 transition-colors ${drop.over ? 'ring-1 ring-inset ring-primary bg-accent/60' : ''}`}
    >
      <span className="w-[22px]" />
      <Folder size={15} className="text-amber-500 flex-shrink-0" fill="currentColor" fillOpacity={0.2} />
      <button type="button" onClick={() => onOpen(folder.id)} title={`Open ${folder.name}`} aria-label={`Open ${folder.name}`}
        className="font-medium text-text truncate text-left hover:text-primary hover:underline">{folder.name}</button>
      <span className="text-[11px] text-muted whitespace-nowrap">{contentsLabel(folder)}</span>
      <div className="flex-1" />
      {canWrite && (
        <div className="flex items-center gap-1 flex-shrink-0">
          <button type="button" className={btn} onClick={() => onRename(folder)} aria-label={`Rename ${folder.name}`}>
            <Pencil size={11} /> Rename
          </button>
          <button type="button" className={btn} onClick={() => onMove(folder)} aria-label={`Move ${folder.name}`}>
            <ArrowLeftRight size={11} /> Move
          </button>
          <button type="button" className={`${btn} hover:text-red-600 hover:border-red-200 hover:bg-red-50`} onClick={() => onDelete(folder)}
            aria-label={`Delete ${folder.name}`}>
            <Trash2 size={11} /> Delete
          </button>
        </div>
      )}
    </li>
  )
}

// ── dialogs ───────────────────────────────────────────────────────────────────

function DialogShell({ label, onClose, busy, children, icon }: {
  label: string; onClose: () => void; busy?: boolean; children: ReactNode; icon?: ReactNode
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !busy && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={label}
        className="bg-card border border-border rounded-xl shadow-xl p-6 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-3 mb-4">
          {icon}
          <p className="font-semibold text-text text-sm flex-1">{label}</p>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="p-1 rounded text-muted hover:text-text"><X size={14} /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

const cancelCls = 'px-4 py-1.5 text-sm rounded-lg border border-border text-muted hover:text-text transition-colors disabled:opacity-50'
const primaryCls = 'px-4 py-1.5 text-sm rounded-lg bg-primary text-white hover:bg-primary/90 transition-colors disabled:opacity-50 flex items-center gap-1.5'

export function FolderNameDialog({ title, where, initial = '', submitLabel, onSubmit, onClose }: {
  title: string; where: string; initial?: string; submitLabel: string
  onSubmit: (name: string) => Promise<void>; onClose: () => void
}) {
  const [name, setName] = useState(initial)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    const err = validateFolderName(name)
    if (err) { setError(err); return }
    setBusy(true)
    try {
      await onSubmit(name.trim())
    } catch (e) {
      setError(getApiErrorMessage(e, 'Could not save the folder'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <DialogShell label={title} onClose={onClose} busy={busy} icon={<FolderPlus size={16} className="text-primary" />}>
      <p className="text-xs text-muted mb-2">In {where}</p>
      <form onSubmit={e => { e.preventDefault(); void submit() }}>
        <input autoFocus value={name} maxLength={120} aria-label="Folder name"
          onChange={e => { setName(e.target.value); setError(null) }}
          className="w-full px-3 py-2 text-sm bg-surface border border-border rounded-lg text-text focus:outline-none focus:ring-1 focus:ring-primary/30" />
        {error && <p role="alert" className="text-xs text-red-600 mt-2">{error}</p>}
        <div className="flex gap-2 justify-end mt-5">
          <button type="button" onClick={onClose} disabled={busy} className={cancelCls}>Cancel</button>
          <button type="submit" disabled={busy} className={primaryCls}>
            {busy && <Loader2 size={13} className="animate-spin" />}{submitLabel}
          </button>
        </div>
      </form>
    </DialogShell>
  )
}

export function MoveToDialog({ title, folders, category, categoryLabel, excluded, current, onSubmit, onClose }: {
  title: string; folders: ChapterFolder[]; category: string; categoryLabel: string
  /** Folder ids that can't be chosen (a folder itself and its sub-folders). */
  excluded?: Set<number>
  /** Where the item(s) currently are (pre-selected is the top level unless given). */
  current?: number | null
  onSubmit: (target: number | null) => Promise<void>; onClose: () => void
}) {
  const [target, setTarget] = useState<number | null | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const rows: { id: number | null; label: string; depth: number }[] = [{ id: null, label: `${categoryLabel} (top level)`, depth: 0 }]
  const walk = (parent: number | null, depth: number) => {
    for (const f of childrenOf(folders, category, parent)) {
      if (excluded?.has(f.id)) continue
      rows.push({ id: f.id, label: f.name, depth })
      walk(f.id, depth + 1)
    }
  }
  walk(null, 1)
  const submit = async () => {
    if (target === undefined) return
    setBusy(true)
    try {
      await onSubmit(target)
    } catch (e) {
      setError(getApiErrorMessage(e, 'Could not move'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <DialogShell label={title} onClose={onClose} busy={busy} icon={<ArrowLeftRight size={16} className="text-primary" />}>
      <div role="radiogroup" aria-label="Destination folder" className="max-h-64 overflow-y-auto bg-surface rounded-lg p-1.5 space-y-0.5">
        {rows.map(r => {
          const isCurrent = (current ?? null) === r.id
          return (
            <label key={r.id ?? 'root'} style={{ paddingLeft: 8 + r.depth * 14 }}
              className={`flex items-center gap-2 py-1.5 pr-2 rounded text-xs cursor-pointer hover:bg-card ${target === r.id ? 'bg-accent text-primary font-semibold' : 'text-text'} ${isCurrent ? 'opacity-60' : ''}`}>
              <input type="radio" name="move-target" checked={target === r.id} disabled={isCurrent}
                onChange={() => setTarget(r.id)} className="accent-primary" />
              {r.id == null ? <FolderOpen size={12} /> : <Folder size={12} />}
              <span className="truncate">{r.label}</span>
              {isCurrent && <span className="text-[10px] text-muted">(current)</span>}
            </label>
          )
        })}
      </div>
      {error && <p role="alert" className="text-xs text-red-600 mt-2">{error}</p>}
      <div className="flex gap-2 justify-end mt-5">
        <button type="button" onClick={onClose} disabled={busy} className={cancelCls}>Cancel</button>
        <button type="button" onClick={() => void submit()} disabled={busy || target === undefined} className={primaryCls}>
          {busy && <Loader2 size={13} className="animate-spin" />}Move here
        </button>
      </div>
    </DialogShell>
  )
}

export function DeleteFolderDialog({ folder, onConfirm, onOpenFolder, onClose }: {
  folder: ChapterFolder; onConfirm: () => Promise<void>; onOpenFolder: (id: number) => void; onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const notEmpty = folder.file_count > 0 || folder.folder_count > 0
  if (notEmpty) {
    const inside = [folder.file_count ? plural(folder.file_count, 'file') : '', folder.folder_count ? plural(folder.folder_count, 'folder') : '']
      .filter(Boolean).join(' and ')
    return (
      <DialogShell label={`Can't delete '${folder.name}'`} onClose={onClose}
        icon={<div className="w-9 h-9 rounded-lg bg-amber-50 flex items-center justify-center"><AlertTriangle size={16} className="text-amber-600" /></div>}>
        <p className="text-sm text-text mb-5">
          Can't delete '{folder.name}' — it has {inside}. Move or delete them first.
        </p>
        <div className="flex gap-2 justify-end">
          <button type="button" onClick={onClose} className={cancelCls}>Close</button>
          <button type="button" onClick={() => { onOpenFolder(folder.id); onClose() }} className={primaryCls}>
            <FolderOpen size={13} /> Open folder
          </button>
        </div>
      </DialogShell>
    )
  }
  const confirm = async () => {
    setBusy(true)
    try {
      await onConfirm()
    } catch (e) {
      setError(getApiErrorMessage(e, 'Could not delete the folder'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <DialogShell label={`Delete folder '${folder.name}'?`} onClose={onClose} busy={busy}
      icon={<div className="w-9 h-9 rounded-lg bg-red-50 flex items-center justify-center"><Trash2 size={16} className="text-red-600" /></div>}>
      <p className="text-sm text-muted mb-5">The folder is empty. This can't be undone.</p>
      {error && <p role="alert" className="text-xs text-red-600 mb-3">{error}</p>}
      <div className="flex gap-2 justify-end">
        <button type="button" onClick={onClose} disabled={busy} className={cancelCls}>Cancel</button>
        <button type="button" onClick={() => void confirm()} disabled={busy}
          className="px-4 py-1.5 text-sm rounded-lg bg-red-600 text-white hover:bg-red-700 transition-colors disabled:opacity-50 flex items-center gap-1.5">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />} Delete
        </button>
      </div>
    </DialogShell>
  )
}

// ── actions hook ──────────────────────────────────────────────────────────────

type DialogState =
  | { kind: 'new'; parentId: number | null }
  | { kind: 'rename'; folder: ChapterFolder }
  | { kind: 'move-folder'; folder: ChapterFolder }
  | { kind: 'delete'; folder: ChapterFolder }
  | { kind: 'move-files'; fileIds: number[]; current: number | null }
  | null

export function useChapterFolderActions({ projectId, chapterId, folders, category, categoryLabel, onOpenFolder, onFilesMoved }: {
  projectId: number
  chapterId: number
  folders: ChapterFolder[]
  /** Backend category of the active left-nav folder (null when it doesn't support sub-folders). */
  category: string | null
  categoryLabel: string
  onOpenFolder: (folderId: number | null) => void
  onFilesMoved?: () => void
}) {
  const qc = useQueryClient()
  const [dialog, setDialog] = useState<DialogState>(null)
  const close = () => setDialog(null)
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: chapterFoldersKey(projectId, chapterId) })
    void qc.invalidateQueries({ queryKey: ['chapter-files', projectId, chapterId] })
  }
  const where = (parentId: number | null) => [categoryLabel, folderPathLabel(folders, parentId)].filter(Boolean).join(' › ')

  const moveFiles = async (fileIds: number[], target: number | null) => {
    if (!fileIds.length) return
    const res = await moveChapterFiles(projectId, chapterId, fileIds, target)
    const dest = where(target)
    if (res.moved) toast.success(`${plural(res.moved, 'file')} moved to ${dest}`)
    for (const r of res.results.filter(x => x.status === 'refused')) {
      toast.error(`${r.filename} not moved: ${r.message ?? 'it is locked'}`)
    }
    refresh()
    onFilesMoved?.()
  }

  const dropFiles = (fileIds: number[], target: number | null) => {
    moveFiles(fileIds, target).catch(e => toast.error(getApiErrorMessage(e, 'Could not move the files')))
  }

  let dialogs: ReactNode = null
  if (dialog && category) {
    if (dialog.kind === 'new') {
      dialogs = (
        <FolderNameDialog title="New folder" where={where(dialog.parentId)} submitLabel="Create" onClose={close}
          onSubmit={async name => {
            await createChapterFolder(projectId, chapterId, { category, name, parent_id: dialog.parentId })
            toast.success(`Folder '${name}' created`)
            refresh(); close()
          }} />
      )
    } else if (dialog.kind === 'rename') {
      const f = dialog.folder
      dialogs = (
        <FolderNameDialog title={`Rename '${f.name}'`} where={where(f.parent_id)} initial={f.name} submitLabel="Rename" onClose={close}
          onSubmit={async name => {
            if (name !== f.name) {
              await updateChapterFolder(projectId, chapterId, f.id, { name })
              toast.success(`Folder renamed to '${name}'`)
              refresh()
            }
            close()
          }} />
      )
    } else if (dialog.kind === 'move-folder') {
      const f = dialog.folder
      dialogs = (
        <MoveToDialog title={`Move '${f.name}' to…`} folders={folders} category={category} categoryLabel={categoryLabel}
          excluded={descendantIds(folders, f.id)} current={f.parent_id} onClose={close}
          onSubmit={async target => {
            await updateChapterFolder(projectId, chapterId, f.id, { parent_id: target })
            toast.success(`'${f.name}' moved to ${where(target)}`)
            refresh(); close()
          }} />
      )
    } else if (dialog.kind === 'delete') {
      const f = dialog.folder
      dialogs = (
        <DeleteFolderDialog folder={f} onClose={close} onOpenFolder={id => onOpenFolder(id)}
          onConfirm={async () => {
            await deleteChapterFolder(projectId, chapterId, f.id)
            toast.success(`Folder '${f.name}' deleted`)
            refresh(); close()
          }} />
      )
    } else if (dialog.kind === 'move-files') {
      const { fileIds, current } = dialog
      dialogs = (
        <MoveToDialog title={`Move ${plural(fileIds.length, 'file')} to…`} folders={folders} category={category}
          categoryLabel={categoryLabel} current={current} onClose={close}
          onSubmit={async target => { await moveFiles(fileIds, target); close() }} />
      )
    }
  }

  return {
    openNew: (parentId: number | null) => setDialog({ kind: 'new', parentId }),
    openRename: (folder: ChapterFolder) => setDialog({ kind: 'rename', folder }),
    openMove: (folder: ChapterFolder) => setDialog({ kind: 'move-folder', folder }),
    openDelete: (folder: ChapterFolder) => setDialog({ kind: 'delete', folder }),
    openMoveFiles: (fileIds: number[], current: number | null) => setDialog({ kind: 'move-files', fileIds, current }),
    dropFiles,
    dialogs,
  }
}

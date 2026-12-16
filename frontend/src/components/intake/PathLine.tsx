import { Copy } from 'lucide-react'
import { toast } from '@/store/useToastStore'

/** "Files at: <path> [Copy]" — where the PM said the files are (the system never reads the share). */
export function PathLine({ path, note, className = '' }: { path?: string | null; note?: string | null; className?: string }) {
  if (!path) return null
  return (
    <div className={`text-[11px] ${className}`} data-testid="path-line">
      <div className="flex items-center gap-1.5 rounded-md bg-surface border border-border px-2 py-1">
        <code className="flex-1 font-mono text-text break-all">{path}</code>
        <button
          type="button"
          aria-label="Copy path"
          title="Copy path"
          className="shrink-0 inline-flex items-center gap-1 text-primary hover:underline"
          onClick={e => {
            e.stopPropagation()
            navigator.clipboard?.writeText(path)
              .then(() => toast.success('Path copied'))
              .catch(() => toast.error('Could not copy the path'))
          }}
        >
          <Copy size={11} /> Copy
        </button>
      </div>
      {note && <div className="mt-0.5 text-muted">Note: <span className="text-text">{note}</span></div>}
    </div>
  )
}

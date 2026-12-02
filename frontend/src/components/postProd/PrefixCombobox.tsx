import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, X } from 'lucide-react'

// Shared by the EOC Question Validator and the EOC Builder, so both tools
// offer the same list of recently used reference prefixes.
const RECENT_PREFIXES_KEY = 'eocValidator.recentPrefixes'
const LEGACY_PREFIX_KEY = 'eocValidator.referencePrefix'
export const RECENT_PREFIXES_MAX = 10

export function readRecentPrefixes(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_PREFIXES_KEY)
    const arr = raw ? JSON.parse(raw) : []
    const list = Array.isArray(arr) ? arr.filter((v): v is string => typeof v === 'string' && v.trim() !== '') : []
    // Carry over the single prefix remembered by earlier versions of the validator page.
    const legacy = localStorage.getItem(LEGACY_PREFIX_KEY)
    if (legacy && !list.includes(legacy)) list.push(legacy)
    return list.slice(0, RECENT_PREFIXES_MAX)
  } catch {
    return []
  }
}

function writeRecentPrefixes(list: string[]) {
  try {
    localStorage.setItem(RECENT_PREFIXES_KEY, JSON.stringify(list.slice(0, RECENT_PREFIXES_MAX)))
    localStorage.removeItem(LEGACY_PREFIX_KEY)
  } catch {
    /* storage unavailable — recent list just won't persist */
  }
}

/** Recent reference prefixes: newest first, kept in this browser. */
export function useRecentPrefixes() {
  const [recent, setRecent] = useState<string[]>(readRecentPrefixes)
  const remember = useCallback((p: string) => {
    setRecent((prev) => {
      const next = [p, ...prev.filter((x) => x !== p)].slice(0, RECENT_PREFIXES_MAX)
      writeRecentPrefixes(next)
      return next
    })
  }, [])
  const forget = useCallback((p: string) => {
    setRecent((prev) => {
      const next = prev.filter((x) => x !== p)
      writeRecentPrefixes(next)
      return next
    })
  }, [])
  return { recent, remember, forget }
}

/** Text box with a dropdown of recently used reference prefixes. */
export function PrefixCombobox({
  value,
  onChange,
  recent,
  onRemove,
  placeholder,
  id = 'eoc-prefix',
}: {
  value: string
  onChange: (v: string) => void
  recent: string[]
  onRemove: (v: string) => void
  placeholder: string
  id?: string
}) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const wrapRef = useRef<HTMLDivElement>(null)
  const listId = `${id}-list`

  const q = value.trim().toLowerCase()
  const items = q ? recent.filter((r) => r.toLowerCase().includes(q) && r !== value.trim()) : recent

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  useEffect(() => setActive(-1), [value, open])

  const pick = (v: string) => {
    onChange(v)
    setOpen(false)
  }

  return (
    <div ref={wrapRef} className="relative">
      <div className="flex">
        <input
          id={id}
          value={value}
          autoComplete="off"
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          onChange={(e) => { onChange(e.target.value); setOpen(true) }}
          onFocus={() => recent.length > 0 && setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, items.length - 1)) }
            else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)) }
            else if (e.key === 'Enter' && open && active >= 0 && items[active]) { e.preventDefault(); pick(items[active]) }
            else if (e.key === 'Escape') setOpen(false)
          }}
          placeholder={placeholder}
          className="w-full px-3 py-2 text-sm rounded-l-lg bg-surface border border-border focus:outline-none focus:border-primary"
        />
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          disabled={recent.length === 0}
          title={recent.length ? 'Recent prefixes' : 'No recent prefixes yet'}
          aria-label="Show recent prefixes"
          className="px-2 rounded-r-lg border border-l-0 border-border bg-surface text-muted hover:text-text disabled:opacity-40"
        >
          <ChevronDown size={15} />
        </button>
      </div>
      {open && items.length > 0 && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-30 left-0 right-0 mt-1 max-h-56 overflow-y-auto rounded-lg border border-border bg-card shadow-lg py-1"
        >
          <li className="px-3 pt-1 pb-1.5 text-[10px] uppercase tracking-wider text-muted font-semibold">Recent</li>
          {items.map((r, i) => (
            <li
              key={r}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(r)}
              className={`flex items-center justify-between gap-2 px-3 py-1.5 text-sm cursor-pointer ${i === active ? 'bg-primary/10 text-primary' : 'hover:bg-surface'}`}
            >
              <span className="font-mono text-xs truncate">{r}</span>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => { e.stopPropagation(); onRemove(r) }}
                className="text-muted hover:text-red-500 shrink-0"
                aria-label={`Remove ${r} from recent`}
                title="Remove from recent"
              >
                <X size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

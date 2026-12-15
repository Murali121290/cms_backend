/** "2026-12-14" → "14-12-2026"; empty → "—". */
export function formatDmy(iso: string | null | undefined): string {
  if (!iso) return '—'
  const [y, m, d] = iso.slice(0, 10).split('-')
  return y && m && d ? `${d}-${m}-${y}` : iso
}

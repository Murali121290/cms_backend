/**
 * Display name of a stored batch number. The first delivery (stored 1, folder batch1/) is the Project launch,
 * not a batch, so stored 2 is shown as "Batch 1", stored 3 as "Batch 2", ... (mirrors stage_service.batch_display).
 * Stored numbers, URLs (?batch=N) and on-disk folders are unchanged.
 */
export function batchLabel(batchNo?: number | null, word = 'Batch'): string {
  const n = Number(batchNo || 1)
  return n <= 1 ? 'Project launch' : `${word} ${n - 1}`
}

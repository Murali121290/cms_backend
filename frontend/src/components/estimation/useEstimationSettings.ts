import { useQuery } from '@tanstack/react-query'
import { estimationsApi } from '@/api/estimations'

/** Categories, types, currencies and company details – all from the estimation_settings table. */
export function useEstimationSettings() {
  return useQuery({ queryKey: ['estimation-settings'], queryFn: estimationsApi.meta, staleTime: 60_000 })
}

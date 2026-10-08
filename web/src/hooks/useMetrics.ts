import { useQuery } from '@tanstack/react-query'

import { fetchMetrics } from '../lib/api'

export function useMetrics(id: number, days: number) {
  return useQuery({
    queryKey: ['metrics', id, days],
    queryFn: () => fetchMetrics(id, days),
    retry: false,
  })
}

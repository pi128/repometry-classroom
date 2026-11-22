import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { fetchMetrics } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useMetrics(id: number, days: number) {
  return useQuery({
    queryKey: ['metrics', id, days],
    queryFn: () => fetchMetrics(id, days),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: REPOSITORY_DATA_FRESH_MS,
  })
}

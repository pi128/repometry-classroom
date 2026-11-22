import { useQuery } from '@tanstack/react-query'

import { fetchOverview } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useOverview(id: number) {
  return useQuery({
    queryKey: ['overview', id],
    queryFn: () => fetchOverview(id),
    retry: false,
    staleTime: REPOSITORY_DATA_FRESH_MS,
  })
}

import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { fetchContributors } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useContributors(id: number, days: number) {
  return useQuery({
    queryKey: ['contributors', id, days],
    queryFn: () => fetchContributors(id, days),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: REPOSITORY_DATA_FRESH_MS,
  })
}

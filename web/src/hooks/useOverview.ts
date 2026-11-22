import { protectedData } from './protectedData'
import { refreshOptions } from './refresh'
import { useQuery } from '@tanstack/react-query'

import { fetchOverview } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useOverview(id: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['overview', id],
      queryFn: ({ signal }) => fetchOverview(id, signal),
      retry: false,
      staleTime: REPOSITORY_DATA_FRESH_MS,
    })
  )
}

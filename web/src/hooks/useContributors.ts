import { protectedData, permittedPreviousData } from './protectedData'
import { refreshOptions } from './refresh'
import { useQuery } from '@tanstack/react-query'

import { fetchContributors } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useContributors(id: number, days: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['contributors', id, days],
      queryFn: ({ signal }) => fetchContributors(id, days, undefined, signal),
      placeholderData: permittedPreviousData,
      retry: false,
      staleTime: REPOSITORY_DATA_FRESH_MS,
    })
  )
}

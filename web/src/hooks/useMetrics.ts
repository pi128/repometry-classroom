import { protectedData, permittedPreviousData } from './protectedData'
import { refreshOptions } from './refresh'
import { useQuery } from '@tanstack/react-query'

import { fetchMetrics } from '../lib/api'

export function useMetrics(id: number, days: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['metrics', id, days],
      queryFn: ({ signal }) => fetchMetrics(id, days, undefined, signal),
      placeholderData: permittedPreviousData,
      retry: false,
    })
  )
}

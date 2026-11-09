import { protectedData } from './protectedData'
import { refreshOptions } from './refresh'
import { useQuery } from '@tanstack/react-query'

import { fetchOverview } from '../lib/api'

export function useOverview(id: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['overview', id],
      queryFn: ({ signal }) => fetchOverview(id, signal),
      retry: false,
    })
  )
}

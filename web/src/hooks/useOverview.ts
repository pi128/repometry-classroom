import { useQuery } from '@tanstack/react-query'

import { fetchOverview } from '../lib/api'

export function useOverview(id: number) {
  return useQuery({
    queryKey: ['overview', id],
    queryFn: () => fetchOverview(id),
    retry: false,
  })
}

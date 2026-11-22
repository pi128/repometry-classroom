import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { fetchActivity, fetchHub } from '../lib/api'

export function useActivity(id: number, days: number) {
  return useQuery({
    queryKey: ['activity', id, days],
    queryFn: () => fetchActivity(id, days),
    placeholderData: keepPreviousData,
    retry: false,
  })
}

export function useHub(days: number) {
  return useQuery({
    queryKey: ['hub', days],
    queryFn: () => fetchHub(days),
    placeholderData: keepPreviousData,
    retry: false,
  })
}

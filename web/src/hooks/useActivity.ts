import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { fetchActivity, fetchHub } from '../lib/api'
import { REPOSITORY_DATA_FRESH_MS } from './usePrefetchRepository'

export function useActivity(id: number, days: number) {
  return useQuery({
    queryKey: ['activity', id, days],
    queryFn: () => fetchActivity(id, days),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: REPOSITORY_DATA_FRESH_MS,
  })
}

export function useHub(days: number) {
  return useQuery({
    queryKey: ['hub', days],
    queryFn: () => fetchHub(days),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: REPOSITORY_DATA_FRESH_MS,
  })
}

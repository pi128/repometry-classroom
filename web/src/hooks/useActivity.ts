import { protectedData, permittedPreviousData } from './protectedData'
import { refreshOptions } from './refresh'
import { useQuery } from '@tanstack/react-query'

import { fetchActivity, fetchHub } from '../lib/api'

export function useActivity(id: number, days: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['activity', id, days],
      queryFn: ({ signal }) => fetchActivity(id, days, undefined, signal),
      placeholderData: permittedPreviousData,
      retry: false,
    })
  )
}

export function useHub(days: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['hub', days],
      queryFn: ({ signal }) => fetchHub(days, undefined, signal),
      placeholderData: permittedPreviousData,
      retry: false,
    })
  )
}

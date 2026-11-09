import { protectedData } from './protectedData'
import { refreshDashboard, refreshOptions } from './refresh'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  addRepository,
  fetchRepositories,
  fetchSuggestions,
  fetchSyncRuns,
  syncRepository,
} from '../lib/api'

export const REPOSITORIES_KEY = ['repositories'] as const

export function useRepositories() {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: REPOSITORIES_KEY,
      queryFn: ({ signal }) => fetchRepositories(signal),
      retry: false,
    })
  )
}

export function useSuggestions(enabled: boolean) {
  return protectedData(
    useQuery({
      queryKey: ['repository-suggestions'],
      queryFn: fetchSuggestions,
      retry: false,
      enabled,
    })
  )
}

export function useAddRepository() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ owner, name }: { owner: string; name: string }) => addRepository(owner, name),
    onSuccess: () => refreshDashboard(queryClient),
  })
}

export function useSyncRepository() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => syncRepository(id),
    // Refetch rather than patching the cache: a sync changes last_synced_at on
    // the server, and guessing at the new value here would show a timestamp the
    // database does not have.
    onSettled: () => refreshDashboard(queryClient),
  })
}

export function useSyncHistory(id: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['sync-runs', id],
      queryFn: ({ signal }) => fetchSyncRuns(id, signal),
      retry: false,
    })
  )
}

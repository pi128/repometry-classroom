import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { addRepository, fetchRepositories, fetchSuggestions, syncRepository } from '../lib/api'

export const REPOSITORIES_KEY = ['repositories'] as const

// Syncing happens on the server (on add, then hourly), so the list refreshes
// itself: quickly while a repository is still waiting for its first sync, and
// once a minute otherwise so a scheduled sync shows up without a reload.
export const FIRST_SYNC_POLL_MS = 5_000
export const IDLE_POLL_MS = 60_000

export function useRepositories() {
  return useQuery({
    queryKey: REPOSITORIES_KEY,
    queryFn: fetchRepositories,
    retry: false,
    refetchInterval: (query) =>
      query.state.data?.some((r) => r.last_synced_at === null) ? FIRST_SYNC_POLL_MS : IDLE_POLL_MS,
  })
}

export function useSuggestions(enabled: boolean) {
  return useQuery({
    queryKey: ['repository-suggestions'],
    queryFn: fetchSuggestions,
    retry: false,
    enabled,
  })
}

export function useAddRepository() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ owner, name }: { owner: string; name: string }) => addRepository(owner, name),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY }),
  })
}

export function useSyncRepository() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => syncRepository(id),
    // Refetch rather than patching the cache: a sync changes last_synced_at on
    // the server, and guessing at the new value here would show a timestamp the
    // database does not have. Everything else a sync can change (the hub, the
    // repository's own page) is refetched too, since those are cached as fresh.
    onSettled: () => queryClient.invalidateQueries(),
  })
}

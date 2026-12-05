import { protectedData } from './protectedData'
import { refreshDashboard, refreshOptions } from './refresh'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import {
  addRepository,
  fetchRepositories,
  fetchSuggestions,
  fetchSyncRuns,
  syncRepository,
} from '../lib/api'

export const REPOSITORIES_KEY = ['repositories'] as const

// Syncing happens on the server (on add, then hourly), so the list refreshes
// itself: quickly while a repository is still waiting for its first sync, and
// once a minute otherwise so a scheduled sync shows up without a reload.
export const FIRST_SYNC_POLL_MS = 5_000
export const IDLE_POLL_MS = 60_000

export function useRepositories() {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: REPOSITORIES_KEY,
      queryFn: ({ signal }) => fetchRepositories(signal),
      retry: false,
      refetchInterval: (query) =>
        query.state.data?.some((r) => r.last_synced_at === null)
          ? FIRST_SYNC_POLL_MS
          : IDLE_POLL_MS,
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
    // database does not have. Everything else a sync can change (the hub, the
    // repository's own page, its sync history) is refetched too, since those
    // are cached as fresh; sign-in state is left alone. Used by useSyncOnOpen;
    // there is no sync button, syncing is automatic.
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

// Opening a repository catches it up with GitHub, unless it synced moments ago
// (going back and forth between pages should not resync every time).
export const SYNC_ON_OPEN_AFTER_MS = 60_000

/**
 * Sync a repository once when its page opens, so what it shows is current.
 *
 * The page renders the stored data straight away; the sync runs alongside and
 * the sections refresh in place when it finishes. A sync is cheap when nothing
 * changed (GitHub answers "not modified" to cached requests), so this costs a
 * few requests, not a re-read of the history.
 */
export function useSyncOnOpen(repositoryId: number) {
  const sync = useSyncRepository()
  const { data: repositories } = useRepositories()
  const repository = repositories?.find((r) => r.id === repositoryId)
  const startedFor = useRef<number | null>(null)
  const { mutate } = sync

  // A sync that finishes on the server without this page's own mutation (the
  // first sync after adding, a scheduled one, or one that was already running
  // when the page's sync was turned away) shows up only as a new
  // last_synced_at on the polled list. When it moves, refetch everything the
  // page shows; otherwise the summary keeps saying "never synced" until a reload.
  const queryClient = useQueryClient()
  const syncedAt = repository?.last_synced_at
  const seenSyncedAt = useRef<string | null | undefined>(undefined)
  useEffect(() => {
    if (syncedAt === undefined) return
    if (seenSyncedAt.current !== undefined && seenSyncedAt.current !== syncedAt) {
      void refreshDashboard(queryClient)
    }
    seenSyncedAt.current = syncedAt
  }, [syncedAt, queryClient])

  useEffect(() => {
    if (!repository || startedFor.current === repositoryId) return
    startedFor.current = repositoryId
    const last = repository.last_synced_at
    const age = last ? Date.now() - new Date(last).getTime() : Infinity
    if (age > SYNC_ON_OPEN_AFTER_MS) mutate(repositoryId)
  }, [repository, repositoryId, mutate])

  return { repository, sync }
}

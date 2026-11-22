import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'

import { fetchActivity, fetchContributors, fetchMetrics, fetchOverview } from '../lib/api'

/**
 * How long a repository page's data counts as fresh. Sections that mount a
 * frame late, or a page reopened from the list, reuse it instead of asking the
 * server again. Data only changes when a sync runs: the sync a page starts
 * when it opens refetches everything, and a scheduled sync shows up within
 * this window.
 */
export const REPOSITORY_DATA_FRESH_MS = 30_000

/** The window a repository's page opens on (RepositoryView's initial state). */
export const DEFAULT_DAYS = 90

/**
 * Starts loading a repository's page while the pointer is still on its link,
 * so the page usually opens already filled. Uses the same query keys as the
 * page's own hooks, and prefetching skips anything already fresh in the cache,
 * so hovering back and forth costs nothing extra.
 */
export function usePrefetchRepository(): (id: number) => void {
  const queryClient = useQueryClient()
  return useCallback(
    (id: number) => {
      const staleTime = REPOSITORY_DATA_FRESH_MS
      void queryClient.prefetchQuery({
        queryKey: ['overview', id],
        queryFn: () => fetchOverview(id),
        staleTime,
      })
      void queryClient.prefetchQuery({
        queryKey: ['metrics', id, DEFAULT_DAYS],
        queryFn: () => fetchMetrics(id, DEFAULT_DAYS),
        staleTime,
      })
      void queryClient.prefetchQuery({
        queryKey: ['activity', id, DEFAULT_DAYS],
        queryFn: () => fetchActivity(id, DEFAULT_DAYS),
        staleTime,
      })
      void queryClient.prefetchQuery({
        queryKey: ['contributors', id, DEFAULT_DAYS],
        queryFn: () => fetchContributors(id, DEFAULT_DAYS),
        staleTime,
      })
    },
    [queryClient]
  )
}

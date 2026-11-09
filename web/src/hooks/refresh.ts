import type { QueryClient } from '@tanstack/react-query'

// Database reads only. GitHub sync is always an explicit mutation.
export const refreshOptions = {
  refetchInterval: 30_000,
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: true,
  refetchOnReconnect: true,
} as const

export function refreshDashboard(client: QueryClient) {
  return Promise.all(
    ['repositories', 'hub', 'overview', 'metrics', 'activity', 'contributors', 'sync-runs'].map(
      (key) => client.invalidateQueries({ queryKey: [key] })
    )
  )
}

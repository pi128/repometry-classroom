import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { addRepository, fetchRepositories, fetchSuggestions, syncRepository } from '../lib/api'

export const REPOSITORIES_KEY = ['repositories'] as const

export function useRepositories() {
  return useQuery({ queryKey: REPOSITORIES_KEY, queryFn: fetchRepositories, retry: false })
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
    // database does not have.
    onSettled: () => queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY }),
  })
}

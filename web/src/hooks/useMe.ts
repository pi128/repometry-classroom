import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { fetchMe, signOut } from '../lib/api'

export const ME_QUERY_KEY = ['me'] as const

export function useMe() {
  return useQuery({
    queryKey: ME_QUERY_KEY,
    queryFn: fetchMe,
    // A 401 is a valid answer here, not a failure, so there is nothing to retry.
    retry: false,
  })
}

export function useSignOut() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: signOut,
    onSuccess: () => {
      // Set directly rather than invalidating: we know the answer, and refetching
      // to be told what we just did would flash the signed-in state again.
      queryClient.setQueryData(ME_QUERY_KEY, null)
    },
  })
}

import { ApiError } from '../lib/api'

export function isAccessDenied(error: unknown): boolean {
  return error instanceof ApiError && [401, 403, 404].includes(error.status)
}

/** Denied payloads must not render, even when React Query retains their cache. */
export function protectedData<T extends { data: unknown; error: unknown }>(query: T) {
  const data: T['data'] | undefined = isAccessDenied(query.error) ? undefined : query.data
  return { ...query, data }
}

export function permittedPreviousData<T>(
  data: T | undefined,
  query: { state: { error: Error | null } } | undefined
): T | undefined {
  return isAccessDenied(query?.state.error) ? undefined : data
}

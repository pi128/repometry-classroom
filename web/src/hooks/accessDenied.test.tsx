import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'

import { useActivity, useHub } from './useActivity'
import { useContributors } from './useContributors'
import { useMetrics } from './useMetrics'
import { useOverview } from './useOverview'
import { useRepositories, useSuggestions, useSyncHistory } from './useRepositories'

afterEach(() => vi.unstubAllGlobals())

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

it.each([401, 403, 404, 503])('handles cached protected payloads on refetch %i', async (status) => {
  let responseStatus = 200
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(
          JSON.stringify(
            responseStatus === 200 ? [{ secret: 'cached' }] : { detail: 'Unavailable' }
          ),
          { status: responseStatus }
        )
    )
  )
  const { client, wrapper } = setup()
  const { result } = renderHook(
    () =>
      [
        useMetrics(1, 90),
        useOverview(1),
        useActivity(1, 90),
        useContributors(1, 90),
        useHub(90),
        useRepositories(),
        useSuggestions(true),
        useSyncHistory(1),
      ].map((query) => ({ ...query })),
    { wrapper }
  )
  await waitFor(() => expect(result.current.every((q) => q.data !== undefined)).toBe(true))
  responseStatus = status
  await act(async () => {
    await client.invalidateQueries()
  })
  await waitFor(() => expect(result.current.every((q) => q.isError)).toBe(true))
  result.current.forEach((query) => {
    if (status === 503) expect(query.data).toEqual([{ secret: 'cached' }])
    else expect(query.data).toBeUndefined()
  })
})

it('does not reuse a denied window as placeholder data for the next window', async () => {
  let denied = false
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => (denied ? new Response('{}', { status: 404 }) : new Response('[1]')))
  )
  const { client, wrapper } = setup()
  const { result, rerender } = renderHook(({ days }) => ({ ...useMetrics(1, days) }), {
    wrapper,
    initialProps: { days: 90 },
  })
  await waitFor(() => expect(result.current.data).toEqual([1]))
  denied = true
  await act(async () => {
    await client.invalidateQueries()
  })
  await waitFor(() => expect(result.current.isError).toBe(true))
  vi.stubGlobal(
    'fetch',
    vi.fn(() => new Promise(() => {}))
  )
  rerender({ days: 30 })
  expect(result.current.data).toBeUndefined()
})

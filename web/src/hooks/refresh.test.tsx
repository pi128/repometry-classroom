import { QueryClient, QueryClientProvider, focusManager } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'

import { useHub } from './useActivity'
import { useAddRepository, useSyncRepository } from './useRepositories'

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  focusManager.setFocused(undefined)
})

it('refreshes visible data at 30 seconds, pauses while hidden and cancels on unmount', async () => {
  vi.useFakeTimers()
  const fetcher = vi.fn().mockImplementation(async () => new Response('{}'))
  vi.stubGlobal('fetch', fetcher)
  const { wrapper } = setup()
  const hook = renderHook(() => useHub(90), { wrapper })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  expect(fetcher).toHaveBeenCalledTimes(1)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30_000)
  })
  expect(fetcher).toHaveBeenCalledTimes(2)
  focusManager.setFocused(false)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(60_000)
  })
  expect(fetcher).toHaveBeenCalledTimes(2)
  focusManager.setFocused(true)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30_000)
  })
  expect(fetcher.mock.calls.length).toBeGreaterThan(1)
  hook.unmount()
  const calls = fetcher.mock.calls.length
  await act(async () => {
    await vi.advanceTimersByTimeAsync(60_000)
  })
  expect(fetcher).toHaveBeenCalledTimes(calls)
})

it.each(['sync', 'add'])(
  'invalidates dashboard queries after %s without touching auth',
  async (kind) => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async () => new Response('{}'))
    )
    const { client, wrapper } = setup()
    const keys = [
      ['repositories'],
      ['hub', 90],
      ['overview', 1],
      ['metrics', 1, 90],
      ['activity', 1, 90],
      ['contributors', 1, 90],
      ['sync-runs', 1],
    ]
    keys.forEach((queryKey) => client.setQueryData(queryKey, {}))
    client.setQueryData(['me'], {})
    const { result } = renderHook(() => ({ sync: useSyncRepository(), add: useAddRepository() }), {
      wrapper,
    })
    await act(async () => {
      if (kind === 'sync') await result.current.sync.mutateAsync(1)
      else await result.current.add.mutateAsync({ owner: 'x', name: 'y' })
    })
    await waitFor(() =>
      keys.forEach((key) => expect(client.getQueryState(key)?.isInvalidated).toBe(true))
    )
    expect(client.getQueryState(['me'])?.isInvalidated).toBe(false)
  }
)

it('aborts an abandoned database request', async () => {
  let signal: AbortSignal | null | undefined
  vi.stubGlobal(
    'fetch',
    vi.fn((_url, options: RequestInit) => {
      signal = options.signal
      return new Promise(() => {})
    })
  )
  const { wrapper } = setup()
  const hook = renderHook(() => useHub(90), { wrapper })
  await waitFor(() => expect(signal).toBeDefined())
  expect(signal?.aborted).toBe(false)
  hook.unmount()
  expect(signal?.aborted).toBe(true)
})

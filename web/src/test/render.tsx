import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'

export function renderWithClient(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

interface RouteResponses {
  me?: Response | (() => Response)
  health?: Response
  logout?: Response
}

/**
 * Route fetches by URL rather than by call order.
 *
 * The components issue their requests concurrently, so a mock that returned
 * responses in sequence would pass or fail depending on which query settled
 * first — which is the kind of test that goes red a month later for no reason.
 */
export function mockApi(routes: RouteResponses) {
  const calls: string[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    calls.push(`${init?.method ?? 'GET'} ${url}`)
    if (url.includes('/api/me')) {
      const value = routes.me ?? new Response('', { status: 401 })
      return typeof value === 'function' ? value() : value.clone()
    }
    if (url.includes('/api/auth/logout')) {
      // 204 is a null-body status; constructing one with a body throws.
      return (routes.logout ?? new Response(null, { status: 204 })).clone()
    }
    if (url.includes('/healthz')) {
      return (
        routes.health ?? new Response(JSON.stringify({ status: 'ok', database: 'ok' }))
      ).clone()
    }
    throw new Error(`unexpected fetch: ${url}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

export const SIGNED_IN = {
  login: 'octocat',
  avatar_url: 'https://avatars.githubusercontent.com/u/583',
  scopes: 'read:user',
}

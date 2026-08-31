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
  repositories?: Response | (() => Response)
  suggestions?: Response
  addRepository?: Response | (() => Response)
  sync?: Response | (() => Response)
}

function pick(value: Response | (() => Response) | undefined, fallback: Response): Response {
  if (value === undefined) return fallback.clone()
  return typeof value === 'function' ? value() : value.clone()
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
      return pick(routes.me, new Response('', { status: 401 }))
    }
    if (url.includes('/sync')) {
      return pick(routes.sync, new Response(JSON.stringify(SYNC_RUN), { status: 200 }))
    }
    if (url.includes('/api/repositories/suggestions')) {
      return (routes.suggestions ?? new Response(JSON.stringify([]))).clone()
    }
    if (url.includes('/api/repositories') && init?.method === 'POST') {
      return pick(routes.addRepository, new Response(JSON.stringify(REPOSITORY), { status: 201 }))
    }
    if (url.includes('/api/repositories')) {
      return pick(routes.repositories, new Response(JSON.stringify([])))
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

export const REPOSITORY = {
  id: 1,
  owner: 'pydantic',
  name: 'pydantic',
  default_branch: 'main',
  last_synced_at: null as string | null,
}

export const SYNC_RUN = {
  id: 1,
  trigger: 'manual',
  status: 'succeeded',
  started_at: '2026-08-31T12:00:00Z',
  finished_at: '2026-08-31T12:00:05Z',
  error: null as string | null,
  stats: { requests: 3, not_modified: 3, cache_hit_rate: 1.0, truncated: [] as string[] },
}

export const SIGNED_IN = {
  login: 'octocat',
  avatar_url: 'https://avatars.githubusercontent.com/u/583',
  scopes: 'read:user',
}

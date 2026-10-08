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
  metrics?: Response | (() => Response)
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
    if (url.includes('/metrics')) {
      return pick(routes.metrics, new Response(JSON.stringify(METRICS_REPORT)))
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

const week = (w: string, n: number, median: number | null) => ({
  week: w,
  n,
  median,
  p75: median === null ? null : median * 2,
  suppressed: median === null,
})

const metric = (key: string, unit: string, median: number | null, n: number) => ({
  key,
  unit,
  summary: { n, median, p75: median === null ? null : median * 2, suppressed: median === null },
  weekly: [week('2026-08-17', 6, median), week('2026-08-24', 2, null)],
  counts: {} as Record<string, number>,
  by_reviewer: null as unknown,
  share: null as unknown,
})

export const METRICS_REPORT = {
  repository_id: 1,
  owner: 'pydantic',
  name: 'pydantic',
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  last_synced_at: new Date(Date.now() - 3600_000).toISOString(),
  metrics: [
    { ...metric('cycle_time', 'seconds', 7200, 100), counts: { closed_unmerged: 3 } },
    metric('time_to_first_review', 'seconds', 1800, 90),
    {
      ...metric('review_turnaround', 'seconds', 3600, 40),
      by_reviewer: [
        { login: 'bob', n: 12, median: 3600, p75: 7200, suppressed: false },
        { login: 'carol', n: 2, median: null, p75: null, suppressed: true },
      ],
    },
    metric('pr_size', 'lines', 150, 100),
    metric('commit_frequency', 'commits', 3, 30),
    {
      ...metric('issue_lead_time', 'seconds', null, 3),
      counts: { closed_duplicate: 4 },
    },
    {
      ...metric('review_participation', 'reviewers', 1, 100),
      share: { n: 100, value: 0.62, suppressed: false },
    },
  ],
}

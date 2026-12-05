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
  syncRuns?: Response | (() => Response)
  sync?: Response | (() => Response)
  metrics?: Response | (() => Response)
  overview?: Response | (() => Response)
  contributors?: Response | (() => Response)
  activity?: Response | (() => Response)
  hub?: Response | (() => Response)
  courses?: Response | (() => Response)
  courseHub?: Response | (() => Response)
  courseImport?: Response | (() => Response)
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
    if (url.includes('/api/courses/') && url.includes('/import')) {
      return pick(routes.courseImport, new Response(JSON.stringify({ added: 0, results: [] })))
    }
    if (url.includes('/api/courses/') && url.includes('/hub')) {
      return pick(routes.courseHub, new Response(JSON.stringify({}), { status: 404 }))
    }
    if (url.includes('/api/courses')) {
      return pick(routes.courses, new Response(JSON.stringify([])))
    }
    if (url.includes('/overview')) {
      return pick(routes.overview, new Response(JSON.stringify(OVERVIEW)))
    }
    if (url.includes('/activity')) {
      return pick(routes.activity, new Response(JSON.stringify(ACTIVITY)))
    }
    if (url.includes('/api/hub')) {
      return pick(routes.hub, new Response(JSON.stringify(HUB)))
    }
    if (url.includes('/contributors')) {
      return pick(routes.contributors, new Response(JSON.stringify(CONTRIBUTORS)))
    }
    if (url.includes('/metrics')) {
      return pick(routes.metrics, new Response(JSON.stringify(METRICS_REPORT)))
    }
    if (url.includes('/syncs')) {
      return pick(routes.syncRuns, new Response(JSON.stringify([])))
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

export const OVERVIEW = {
  summary: {
    owner: 'pydantic',
    name: 'pydantic',
    description: 'Data validation using Python type hints',
    homepage: 'https://docs.pydantic.dev',
    stars: 25000,
    forks: 2200,
    watchers: 140,
    open_issues_and_prs: 480,
    license_spdx: 'MIT',
    topics: ['python', 'validation'],
    archived: false,
    primary_language: 'Python',
    github_created_at: '2017-05-03T21:23:58Z',
    pushed_at: '2026-08-30T10:00:00Z',
    last_synced_at: '2026-08-31T12:00:00Z' as string | null,
  },
  languages: {
    items: [
      { language: 'Python', bytes: 9700, share: 0.97 },
      { language: 'Rust', bytes: 250, share: 0.025 },
      { language: 'Makefile', bytes: 50, share: 0.005 },
    ],
    total_bytes: 10000,
    unavailable: null as string | null,
  },
}

const person = (
  login: string,
  commits: number,
  opened: number,
  merged: number,
  reviews: number
) => ({
  id: `test-${login}`,
  login,
  avatar_url: null,
  email_only: false,
  commits,
  prs_opened: opened,
  prs_merged: merged,
  reviews,
})

export const CONTRIBUTORS = {
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  all_time: {
    items: [
      {
        position: 1,
        login: 'samuelcolvin',
        name: null,
        avatar_url: null,
        anonymous: false,
        is_bot: false,
        contributions: 1800,
      },
      {
        position: 2,
        login: null,
        name: 'Ann Example',
        avatar_url: null,
        anonymous: true,
        is_bot: false,
        contributions: 6,
      },
      {
        position: 3,
        login: 'dependabot[bot]',
        name: null,
        avatar_url: null,
        anonymous: false,
        is_bot: true,
        contributions: 5,
      },
    ],
    total: 3,
    anonymous_count: 1,
    unavailable: null as string | null,
  },
  window: {
    people: [
      person('alice', 10, 3, 2, 8),
      person('bob', 1, 0, 0, 2),
      ...Array.from({ length: 28 }, (_, i) => person(`dev${i + 1}`, 1, 0, 0, 0)),
    ],
    bot_activity: { commits: 9, prs_opened: 3, prs_merged: 3, reviews: 0 },
  },
}

const activityWeek = (i: number) => `2026-06-${String(1 + i * 7).padStart(2, '0')}`

export const ACTIVITY = {
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  commits: {
    total: 12,
    authors: 3,
    // Monday 09:00 UTC is the busiest hour.
    grid: Array.from({ length: 7 }, (_, d) =>
      Array.from({ length: 24 }, (_, h) => (d === 0 && h === 9 ? 5 : d < 5 && h === 14 ? 1 : 0))
    ),
    weekly: [0, 1, 2, 3].map((i) => ({ week: activityWeek(i), commits: 3, authors: 2 })),
  },
  issues: {
    opened: 6,
    closed: 4,
    open_now: 9,
    closed_by_reason: { completed: 3, not_planned: 1 },
    weekly: [0, 1, 2, 3].map((i) => ({
      week: activityWeek(i),
      opened: 2,
      closed: 1,
      open_at_end: 6 + i,
    })),
  },
}

export const HUB = {
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  totals: {
    repositories: 2,
    synced: 1,
    merged_prs: 40,
    merged_unreviewed: 6,
    commits: 120,
    issues_opened: 15,
    issues_closed: 11,
    issues_open: 30,
    people: 18,
  },
  repositories: [
    {
      id: 1,
      owner: 'pydantic',
      name: 'pydantic',
      last_synced_at: '2026-08-30T12:00:00Z',
      cycle_time: { median: 7200, n: 40 },
      time_to_first_review: { median: 3600, n: 30 },
      merged_prs: 40,
      merged_unreviewed: 6,
      commits: 120,
      issues_opened: 15,
      issues_closed: 11,
      issues_open: 30,
      people: 18,
    },
    {
      id: 2,
      owner: 'encode',
      name: 'httpx',
      last_synced_at: null,
      cycle_time: { median: null, n: 0 },
      time_to_first_review: { median: null, n: 0 },
      merged_prs: 0,
      merged_unreviewed: 0,
      commits: 0,
      issues_opened: 0,
      issues_closed: 0,
      issues_open: 0,
      people: 0,
    },
  ],
}

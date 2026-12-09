import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import App from '../App'
import type { AccountReport } from '../lib/accounts'
import { accountsCsv, csvCell } from '../lib/accounts'
import { SIGNED_IN, mockApi, renderWithClient } from '../test/render'

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState({}, '', '/')
})

const REPORT: AccountReport = {
  id: 'r1',
  status: 'done',
  error: null,
  created_at: '2026-12-09T18:00:00Z',
  finished_at: '2026-12-09T18:01:00Z',
  max_repos: 20,
  total: 2,
  done: 2,
  rejected: [{ line: 3, text: 'https://gitlab.com/x', reason: 'not a github.com address' }],
  accounts: [
    {
      target: 'pallets',
      login: 'pallets',
      error: null,
      name: 'Pallets',
      kind: 'Organization',
      avatar_url: null,
      html_url: 'https://github.com/pallets',
      public_repos: 41,
      listed_repos: 41,
      list_truncated: false,
      forks: 2,
      analysed_repos: 2,
      multi_contributor_repos: 1,
      median_contributors: 3.5,
      max_contributors: 6,
      unique_contributors: 7,
      total_contributions: 120,
      calendar_contributions: null,
      languages: [{ language: 'Python', repos: 30 }],
      top_contributors: [{ login: 'davidism', avatar_url: null, contributions: 90, repos: 2 }],
      weekly_commits: Array.from({ length: 52 }, () => 2),
      weekly_repos: 2,
      repos: [
        {
          name: 'flask',
          full_name: 'pallets/flask',
          html_url: 'https://github.com/pallets/flask',
          language: 'Python',
          stars: 1,
          forks: 1,
          archived: false,
          pushed_at: '2026-12-01T00:00:00Z',
          contributors: 6,
          contributions: 100,
          note: null,
        },
      ],
    },
    { target: 'nobody-here', login: 'nobody-here', error: 'not found on GitHub' },
  ],
}

it('uploads a CSV, starts a report, and shows one row per account', async () => {
  window.history.replaceState({}, '', '/?view=accounts')
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  const { calls } = mockApi({
    me: () => new Response(JSON.stringify(SIGNED_IN)),
    startAccountReport: () =>
      new Response(JSON.stringify({ ...REPORT, status: 'running', done: 0 }), { status: 202 }),
    accountReport: () => new Response(JSON.stringify(REPORT)),
  })
  renderWithClient(<App />)

  const file = new File(
    ['https://github.com/pallets \r\nhttps://github.com/nobody-here \r\n'],
    'list.csv',
    {
      type: 'text/csv',
    }
  )
  await userEvent.upload(await screen.findByLabelText('Upload a CSV'), file)
  expect(await screen.findByDisplayValue(/github.com\/pallets/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /Analyse 2 lines/ }))

  const table = await screen.findByRole('table')
  expect(within(table).getByText('pallets')).toBeInTheDocument()
  expect(within(table).getByText('41')).toBeInTheDocument()
  expect(within(table).getByText('not found on GitHub')).toBeInTheDocument()
  expect(screen.getByRole('img', { name: '104 commits in the last 52 weeks' })).toBeInTheDocument()
  expect(window.location.search).toBe('?view=accounts&report=r1')
  expect(calls.some((c) => c.startsWith('POST') && c.includes('/api/accounts/reports'))).toBe(true)

  fireEvent.click(within(table).getByRole('button', { name: /pallets/ }))
  expect(await screen.findByRole('link', { name: 'davidism' })).toBeInTheDocument()
  expect(screen.getByText('1 line skipped')).toBeInTheDocument()
})

it('exports a CSV that a spreadsheet cannot run as a formula', () => {
  expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`)
  expect(csvCell('-1')).toBe("'-1")
  const text = accountsCsv(REPORT)
  const [header, first, second] = text.trim().split('\r\n')
  expect(header).toContain('public_repos')
  expect(first).toContain('pallets,Organization,41,2,1,3.5,6,7,120,,104,Python (30),davidism (90),')
  expect(second).toContain('not found on GitHub')
})

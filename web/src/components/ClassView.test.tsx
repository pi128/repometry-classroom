import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import type { CourseHub } from '../lib/api'
import { SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))
const figure = { median: null, n: 0 }

const HUB: CourseHub = {
  course: { id: 1, name: 'CS 4850 Fall 2026', repositories: 2, created_at: '2026-12-05T00:00:00Z' },
  since: '2026-06-08T00:00:00Z',
  until: '2026-12-05T00:00:00Z',
  hidden: 0,
  repositories: [
    {
      id: 7,
      owner: 'team-a',
      name: 'app',
      label: 'SP-1 Alpha',
      last_synced_at: new Date().toISOString(),
      cycle_time: figure,
      time_to_first_review: figure,
      merged_prs: 3,
      merged_unreviewed: 0,
      commits: 41,
      issues_opened: 0,
      issues_closed: 0,
      issues_open: 0,
      people: 1,
      prs_opened: 5,
      reviews: 4,
      contributors: [
        {
          identity: 'a',
          login: 'ada-lovelace',
          avatar_url: null,
          email_only: false,
          commits: 41,
          prs_opened: 5,
          prs_merged: 3,
          reviews: 4,
        },
      ],
    },
    {
      id: 8,
      owner: 'team-b',
      name: 'site',
      label: null,
      last_synced_at: null,
      cycle_time: figure,
      time_to_first_review: figure,
      merged_prs: 0,
      merged_unreviewed: 0,
      commits: 0,
      issues_opened: 0,
      issues_closed: 0,
      issues_open: 0,
      people: 0,
      prs_opened: 0,
      reviews: 0,
      contributors: [],
    },
  ],
}

beforeEach(() => {
  window.history.pushState({}, '', '/?class=1')
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.pushState({}, '', '/')
})

describe('class view', () => {
  it('lists each project with its team label and shows students on demand', async () => {
    mockApi({ me: signedIn, courseHub: () => new Response(JSON.stringify(HUB)) })
    renderWithClient(<App />)

    expect(await screen.findByRole('heading', { name: 'CS 4850 Fall 2026' })).toBeInTheDocument()
    expect(screen.getByText('SP-1 Alpha')).toBeInTheDocument()
    expect(screen.getByText('team-b/site')).toBeInTheDocument()
    expect(screen.getByText(/syncing/i)).toBeInTheDocument()
    expect(screen.queryByText('ada-lovelace')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /show students for team-a\/app/i }))

    expect(screen.getByText('ada-lovelace')).toBeInTheDocument()
  })

  it('reports each imported line on its own', async () => {
    const empty = { ...HUB, course: { ...HUB.course, repositories: 0 }, repositories: [] }
    const { calls } = mockApi({
      me: signedIn,
      courseHub: () => new Response(JSON.stringify(empty)),
      courseImport: () =>
        new Response(
          JSON.stringify({
            added: 1,
            results: [
              {
                line: 1,
                input: 'SP-1 Alpha team-a/app',
                status: 'added',
                message: null,
                owner: 'team-a',
                name: 'app',
                label: 'SP-1 Alpha',
                repository_id: 7,
              },
              {
                line: 2,
                input: 'team-c/gone',
                status: 'not_found',
                message: 'team-c/gone does not exist, or is not visible to you.',
                owner: 'team-c',
                name: 'gone',
                label: null,
                repository_id: null,
              },
            ],
          })
        ),
    })
    renderWithClient(<App />)

    const box = await screen.findByLabelText(/repositories to add/i)
    await userEvent.type(box, 'SP-1 Alpha team-a/app{enter}team-c/gone')
    await userEvent.click(screen.getByRole('button', { name: /add to class/i }))

    expect(await screen.findByText(/1 added/)).toBeInTheDocument()
    expect(screen.getByText('Not found')).toBeInTheDocument()
    expect(screen.getByText(/does not exist, or is not visible/)).toBeInTheDocument()
    expect(calls.some((c) => c.startsWith('POST') && c.includes('/api/courses/1/import'))).toBe(
      true
    )
  })
})

import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { ACTIVITY, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

describe('activity panels', () => {
  it('shows commit totals, the busiest day, and the heatmap summary', async () => {
    window.history.replaceState({}, '', '/?repo=1')
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const commits = await screen.findByRole('region', { name: 'Commit patterns' })
    expect(within(commits).getByText('12')).toBeInTheDocument()
    expect(within(commits).getByText('3')).toBeInTheDocument()
    expect(within(commits).getByRole('img', { name: /Most commits land on/ })).toBeInTheDocument()
  })

  it('keeps UTC buckets across seasonal and fractional local offsets', async () => {
    vi.spyOn(Date.prototype, 'getTimezoneOffset').mockReturnValue(-345)
    const grid = Array.from({ length: 7 }, () => Array<number>(24).fill(0))
    grid[0]![13] = 1
    window.history.replaceState({}, '', '/?repo=1')
    mockApi({
      me: signedIn,
      activity: () =>
        new Response(
          JSON.stringify({
            ...ACTIVITY,
            commits: { ...ACTIVITY.commits, total: 1, grid },
          })
        ),
    })
    renderWithClient(<App />)
    const panel = await screen.findByRole('region', { name: 'Commit patterns' })
    expect(within(panel).getByText('When commits happen (UTC)')).toBeInTheDocument()
    expect(
      within(panel).getByRole('img', { name: 'Most commits land on Mon around 1p UTC.' })
    ).toBeInTheDocument()
    expect(within(panel).getByTitle('Mon 1p UTC: 1 commit')).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it('shows the issue lifecycle and how issues were closed', async () => {
    window.history.replaceState({}, '', '/?repo=1')
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const issues = await screen.findByRole('region', { name: 'Issue lifecycle' })
    expect(within(issues).getByText('Open now')).toBeInTheDocument()
    expect(within(issues).getByText('9')).toBeInTheDocument()
    expect(within(issues).getByText('Not planned')).toBeInTheDocument()
  })

  it('a failure here leaves the rest of the page standing', async () => {
    window.history.replaceState({}, '', '/?repo=1')
    mockApi({ me: signedIn, activity: () => new Response('nope', { status: 500 }) })
    renderWithClient(<App />)

    expect(await screen.findByText(/Could not load activity/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
  })
})

describe('hub', () => {
  it('rolls up every repository and links each synced one', async () => {
    mockApi({
      me: signedIn,
      repositories: new Response(JSON.stringify([])),
    })
    renderWithClient(<App />)

    const hub = await screen.findByRole('region', { name: 'Across your repositories' })
    expect(within(hub).getByText('1 of 2 synced · last 90 days')).toBeInTheDocument()
    expect(within(hub).getByText('PRs merged', { selector: 'p' })).toBeInTheDocument()
    expect(within(hub).getByRole('link', { name: 'pydantic/pydantic' })).toHaveAttribute(
      'href',
      '?repo=1'
    )
    expect(within(hub).queryByRole('link', { name: 'encode/httpx' })).not.toBeInTheDocument()
  })
})

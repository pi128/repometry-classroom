import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { REPOSITORY, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

function openMetrics() {
  window.history.replaceState({}, '', '/?repo=1')
}

describe('metrics view', () => {
  it('is reachable from the repository list', async () => {
    mockApi({ me: signedIn, repositories: new Response(JSON.stringify([REPOSITORY])) })
    renderWithClient(<App />)
    const link = await screen.findByRole('link', { name: /view metrics/i })
    expect(link).toHaveAttribute('href', '?repo=1')
  })

  it('shows seven cards with median, p75 and n', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    expect(await screen.findByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(7)
    const cycle = screen.getByRole('article', { name: /pr cycle time/i })
    expect(within(cycle).getByText('2.0 h')).toBeInTheDocument()
    expect(within(cycle).getByText(/p75 4\.0 h · n = 100/)).toBeInTheDocument()
    expect(within(cycle).getByText(/3 closed without merging/)).toBeInTheDocument()
  })

  it('says "not enough data" instead of a number when suppressed', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const lead = await screen.findByRole('article', { name: /issue lead time/i })
    expect(within(lead).getByText('Not enough data (n = 3)')).toBeInTheDocument()
    expect(within(lead).getByText(/4 closed as duplicate/)).toBeInTheDocument()
  })

  it('shows the participation share and per-reviewer turnaround', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const participation = await screen.findByRole('article', { name: /review participation/i })
    expect(within(participation).getByText(/62% of merged pull requests/)).toBeInTheDocument()
    const turnaround = screen.getByRole('article', { name: /review turnaround/i })
    expect(within(turnaround).getByText('bob')).toBeInTheDocument()
    expect(within(turnaround).getByText(/1 reviewer with fewer than 5 reviews/)).toBeInTheDocument()
  })

  it('asks for a different window when one is picked', async () => {
    openMetrics()
    const user = userEvent.setup()
    const { calls } = mockApi({ me: signedIn })
    renderWithClient(<App />)

    await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    await user.click(screen.getByRole('button', { name: '30 days' }))

    expect(screen.getByRole('button', { name: '30 days' })).toHaveAttribute('aria-pressed', 'true')
    const metricCalls = calls.filter((c) => c.includes('/metrics'))
    expect(metricCalls.length).toBeGreaterThanOrEqual(2)
  })

  it('says plainly when the repository is not visible', async () => {
    openMetrics()
    mockApi({
      me: signedIn,
      metrics: () =>
        new Response(JSON.stringify({ detail: 'Unknown repository' }), { status: 404 }),
    })
    renderWithClient(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent(/not found, or not visible to you/i)
  })
})

import { screen, waitFor, within } from '@testing-library/react'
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

  it('shows seven cards with the median and how many items it is from', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    expect(await screen.findByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    // The metric cards sit below the fold and are built a frame after the page opens.
    expect(await screen.findAllByRole('article')).toHaveLength(7)
    const cycle = screen.getByRole('article', { name: /pr cycle time/i })
    expect(within(cycle).getByText('2.0 h')).toBeInTheDocument()
    expect(within(cycle).getByText(/typical of 100 merged pull requests/)).toBeInTheDocument()
    expect(within(cycle).getByText(/3 closed without merging/)).toBeInTheDocument()
  })

  it('asks for the metrics once, though two sections show them', async () => {
    // The dashboard and the "All seven metrics" section share one query. The
    // second mounts a frame later; it must reuse the first answer, not refetch.
    openMetrics()
    const fetchSpy = mockApi({ me: signedIn }).fetchMock
    renderWithClient(<App />)

    expect(await screen.findAllByRole('article')).toHaveLength(7)
    await new Promise((resolve) => setTimeout(resolve, 50))
    const metricCalls = fetchSpy.mock.calls.filter(([input]) => String(input).includes('/metrics'))
    expect(metricCalls).toHaveLength(1)
  })

  it('says "not enough data" instead of a number when suppressed', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const lead = await screen.findByRole('article', { name: /issue lead time/i })
    expect(within(lead).getByText('Not enough data yet (3 so far)')).toBeInTheDocument()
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

  it('keeps the heading and picker up while a new window loads', async () => {
    openMetrics()
    const user = userEvent.setup()
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const fetchSpy = mockApi({ me: signedIn }).fetchMock
    const base = fetchSpy.getMockImplementation()!
    let metricRequests = 0
    fetchSpy.mockImplementation(async (input, init) => {
      if (String(input).includes('/metrics') && ++metricRequests === 2) await gate
      return base(input, init)
    })
    renderWithClient(<App />)

    await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    await screen.findAllByRole('article')
    await user.click(screen.getByRole('button', { name: '30 days' }))

    expect(screen.getByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '30 days' })).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(7)
    expect(screen.getByText('Updating…')).toBeInTheDocument()
    release()
    await waitFor(() => expect(screen.queryByText('Updating…')).not.toBeInTheDocument())
  })

  it('keeps the picker when a window fails, so the user can go back', async () => {
    openMetrics()
    const user = userEvent.setup()
    const fetchSpy = mockApi({ me: signedIn }).fetchMock
    const base = fetchSpy.getMockImplementation()!
    let metricRequests = 0
    fetchSpy.mockImplementation(async (input, init) => {
      if (String(input).includes('/metrics') && ++metricRequests === 2) {
        return new Response(JSON.stringify({ detail: 'boom' }), { status: 500 })
      }
      return base(input, init)
    })
    renderWithClient(<App />)

    await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    await user.click(screen.getByRole('button', { name: '30 days' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '90 days' }))
    expect(await screen.findByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it.each(['abc', ''])('ignores a non-numeric ?repo=%s and shows the list', async (value) => {
    window.history.replaceState({}, '', `/?repo=${value}`)
    const { calls } = mockApi({
      me: signedIn,
      repositories: new Response(JSON.stringify([REPOSITORY])),
    })
    renderWithClient(<App />)
    expect(await screen.findByRole('link', { name: /view metrics/i })).toBeInTheDocument()
    expect(calls.filter((c) => c.includes('/metrics'))).toHaveLength(0)
  })
})

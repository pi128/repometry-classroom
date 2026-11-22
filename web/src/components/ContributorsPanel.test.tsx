import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { CONTRIBUTORS, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

async function openPanel(routes: Parameters<typeof mockApi>[0] = {}) {
  window.history.replaceState({}, '', '/?repo=1')
  const api = mockApi({ me: signedIn, ...routes })
  renderWithClient(<App />)
  const panel = await screen.findByRole('region', { name: 'Contributors' })
  return { panel, api }
}

describe('contributors panel', () => {
  it('opens on "In this window" with the top 25, alice first, and the bot line', async () => {
    const { panel } = await openPanel()
    expect(within(panel).getByRole('tab', { name: 'In this window' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    const table = await within(panel).findByRole('table')
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(26)
    expect(within(rows[1] as HTMLElement).getByText('alice')).toBeInTheDocument()
    expect(within(panel).getByText(/Bots: 9 commits, 3 PRs opened, 3 merged/)).toBeInTheDocument()
  })

  it('uses opaque identities for same-name anonymous rows', async () => {
    const warning = vi.spyOn(console, 'error').mockImplementation(() => {})
    const people = ['opaque-one', 'opaque-two'].map((id) => ({
      ...CONTRIBUTORS.window.people[0],
      id,
      login: 'Sam',
      email_only: true,
    }))
    const { panel } = await openPanel({
      contributors: () =>
        new Response(
          JSON.stringify({ ...CONTRIBUTORS, window: { ...CONTRIBUTORS.window, people } })
        ),
    })
    expect(await within(panel).findAllByText('Sam')).toHaveLength(2)
    expect(warning.mock.calls.flat().join(' ')).not.toContain('same key')
    warning.mockRestore()
  })

  it('"Show all 30" shows every person', async () => {
    const user = userEvent.setup()
    const { panel } = await openPanel()
    await user.click(await within(panel).findByRole('button', { name: 'Show all 30' }))
    expect(within(within(panel).getByRole('table')).getAllByRole('row')).toHaveLength(31)
  })

  it('re-sorts by a column', async () => {
    const user = userEvent.setup()
    const { panel } = await openPanel()
    await user.click(await within(panel).findByRole('button', { name: /Reviews/ }))
    const rows = within(within(panel).getByRole('table')).getAllByRole('row')
    expect(within(rows[1] as HTMLElement).getByText('alice')).toBeInTheDocument()
    expect(within(rows[2] as HTMLElement).getByText('bob')).toBeInTheDocument()
  })

  it('"All time" shows GitHub\'s ranking, the unmatched email, and the footer', async () => {
    const user = userEvent.setup()
    const { panel } = await openPanel()
    await user.click(await within(panel).findByRole('tab', { name: 'All time' }))
    expect(within(panel).getByText('samuelcolvin')).toBeInTheDocument()
    expect(within(panel).getByText('Ann Example')).toBeInTheDocument()
    expect(within(panel).getByText('unmatched email')).toBeInTheDocument()
    expect(within(panel).getByText(/ranks by commits only/)).toBeInTheDocument()
    expect(
      within(panel).getByText(/1 contributor whose commit email GitHub couldn.t match/)
    ).toBeInTheDocument()
  })

  it('says when GitHub could not list contributors', async () => {
    const user = userEvent.setup()
    const tooLarge = {
      ...CONTRIBUTORS,
      all_time: { ...CONTRIBUTORS.all_time, items: [], unavailable: 'too_large' },
    }
    const { panel } = await openPanel({
      contributors: () => new Response(JSON.stringify(tooLarge)),
    })
    await user.click(await within(panel).findByRole('tab', { name: 'All time' }))
    expect(
      await within(panel).findByText('Too many contributors for GitHub to list.')
    ).toBeInTheDocument()
  })

  it('says so when nobody was active', async () => {
    const empty = { ...CONTRIBUTORS, window: { ...CONTRIBUTORS.window, people: [] } }
    const { panel } = await openPanel({ contributors: () => new Response(JSON.stringify(empty)) })
    expect(await within(panel).findByText('No human activity in this window.')).toBeInTheDocument()
  })

  it.each([
    { commits: 9, prs_opened: 3, prs_merged: 3, reviews: 2 },
    { commits: 0, prs_opened: 0, prs_merged: 0, reviews: 2 },
  ])('shows bot-only activity including reviews: %j', async (bots) => {
    const empty = {
      ...CONTRIBUTORS,
      window: { ...CONTRIBUTORS.window, people: [], bot_activity: bots },
    }
    const { panel } = await openPanel({ contributors: () => new Response(JSON.stringify(empty)) })
    expect(await within(panel).findByText('No human activity in this window.')).toBeInTheDocument()
    expect(
      within(panel).getByText(
        new RegExp(
          `Bots: ${bots.commits} commits, ${bots.prs_opened} PRs opened, ${bots.prs_merged} merged, 2 reviews`
        )
      )
    ).toBeInTheDocument()
    expect(within(panel).queryByRole('table')).not.toBeInTheDocument()
  })

  it('re-fetches when the window changes', async () => {
    const user = userEvent.setup()
    const { api } = await openPanel()
    await user.click(screen.getByRole('button', { name: '30 days' }))
    await waitFor(() =>
      expect(api.calls.filter((c) => c.includes('/contributors')).length).toBeGreaterThanOrEqual(2)
    )
  })

  it('a failure here does not hide the summary or the metrics', async () => {
    const { panel } = await openPanel({
      contributors: () => new Response('nope', { status: 500 }),
    })
    expect(await within(panel).findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(await screen.findAllByRole('article')).toHaveLength(7)
  })
})

import { act, screen, waitFor } from '@testing-library/react'
import { focusManager } from '@tanstack/react-query'
import { StrictMode } from 'react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { REPOSITORY, SIGNED_IN, SYNC_RUN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))
const SYNC = 'POST http://localhost:8000/api/repositories/1/sync'

beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

async function openRepository(lastSyncedAt: string | null, sync?: () => Response) {
  const repositories = () =>
    new Response(JSON.stringify([{ ...REPOSITORY, last_synced_at: lastSyncedAt }]))
  const api = mockApi({ me: signedIn, repositories, ...(sync ? { sync } : {}) })
  const user = userEvent.setup()
  // StrictMode runs effects twice in development, as main.tsx does: a page
  // must still start only one sync.
  renderWithClient(
    <StrictMode>
      <App />
    </StrictMode>
  )
  await user.click(await screen.findByRole('link', { name: /view metrics/i }))
  return api
}

describe('opening a repository', () => {
  it('refreshes the page when a sync it did not start finishes', async () => {
    // The first sync after adding runs in the background; the page only sees it
    // as last_synced_at appearing on the polled list.
    let synced: string | null = null
    const repositories = () =>
      new Response(JSON.stringify([{ ...REPOSITORY, last_synced_at: synced }]))
    const { calls } = mockApi({ me: signedIn, repositories })
    const user = userEvent.setup()
    renderWithClient(<App />)
    await user.click(await screen.findByRole('link', { name: /view metrics/i }))
    await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    const overviewsBefore = calls.filter((c) => c.includes('/overview')).length

    synced = new Date().toISOString()
    act(() => {
      focusManager.setFocused(false)
      focusManager.setFocused(true)
    })

    await waitFor(() =>
      expect(calls.filter((c) => c.includes('/overview')).length).toBeGreaterThan(overviewsBefore)
    )
    focusManager.setFocused(undefined)
  })

  it('syncs it with GitHub, once', async () => {
    const anHourAgo = new Date(Date.now() - 3600_000).toISOString()
    const { calls } = await openRepository(anHourAgo)

    expect(await screen.findByText(/up to date with github/i)).toBeInTheDocument()
    expect(calls.filter((c) => c === SYNC)).toHaveLength(1)
  })

  it('does not resync a repository that synced moments ago', async () => {
    const { calls } = await openRepository(new Date().toISOString())

    expect(await screen.findByText(/up to date with github · synced just now/i)).toBeInTheDocument()
    expect(calls).not.toContain(SYNC)
  })

  it('says so when the sync fails, and keeps showing the stored data', async () => {
    const anHourAgo = new Date(Date.now() - 3600_000).toISOString()
    await openRepository(
      anHourAgo,
      () =>
        new Response(
          JSON.stringify({ ...SYNC_RUN, status: 'failed', error: 'GitHub returned 403' })
        )
    )

    expect(await screen.findByText(/could not sync with github just now/i)).toHaveTextContent(
      /showing data from 1 hour ago/i
    )
    expect(screen.getByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
  })

  it('warns when the sync only read part of the history', async () => {
    const anHourAgo = new Date(Date.now() - 3600_000).toISOString()
    await openRepository(
      anHourAgo,
      () =>
        new Response(
          JSON.stringify({
            ...SYNC_RUN,
            stats: { ...SYNC_RUN.stats, truncated: ['page cap of 50 reached'] },
          })
        )
    )

    expect(await screen.findByText(/only part of the history was read/i)).toBeInTheDocument()
  })
})

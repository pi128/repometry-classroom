import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { REPOSITORY, SIGNED_IN, SYNC_RUN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('repository list', () => {
  it('offers a way in when there is nothing yet', async () => {
    mockApi({ me: signedIn })
    renderWithClient(<App />)
    expect(await screen.findByText(/no repositories yet/i)).toBeInTheDocument()
  })

  it('says plainly when a repository has never been read', async () => {
    mockApi({ me: signedIn, repositories: new Response(JSON.stringify([REPOSITORY])) })
    renderWithClient(<App />)

    expect(await screen.findByText('pydantic/pydantic')).toBeInTheDocument()
    expect(screen.getByText(/never synced/i)).toBeInTheDocument()
    expect(screen.getByText(/its first sync is running/i)).toBeInTheDocument()
  })

  it('shows how long ago a repository was read', async () => {
    const anHourAgo = new Date(Date.now() - 3600_000).toISOString()
    mockApi({
      me: signedIn,
      repositories: new Response(JSON.stringify([{ ...REPOSITORY, last_synced_at: anHourAgo }])),
    })
    renderWithClient(<App />)
    expect(await screen.findByText(/1 hour ago/i)).toBeInTheDocument()
  })

  it.each(['failed', 'partial'])('restores %s sync state on initial load', async (status) => {
    const latest_sync = {
      ...SYNC_RUN,
      status: status === 'failed' ? 'failed' : 'succeeded',
      error: 'Saved failure',
      stats: { truncated: status === 'partial' ? ['page cap'] : [] },
    }
    mockApi({
      me: signedIn,
      repositories: new Response(
        JSON.stringify([{ ...REPOSITORY, last_synced_at: new Date().toISOString(), latest_sync }])
      ),
    })
    renderWithClient(<App />)
    expect(
      await screen.findByText(
        status === 'failed' ? /Last sync failed: Saved failure/ : /Partial read:/
      )
    ).toBeInTheDocument()
    expect(screen.queryByText('Up to date')).not.toBeInTheDocument()
  })

  it('has no sync button, because syncing is automatic', async () => {
    mockApi({ me: signedIn, repositories: new Response(JSON.stringify([REPOSITORY])) })
    renderWithClient(<App />)

    await screen.findByRole('link', { name: /view metrics/i })
    expect(screen.queryByRole('button', { name: /sync/i })).not.toBeInTheDocument()
  })
})

describe('adding a repository', () => {
  it('accepts owner/name', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({ me: signedIn })
    renderWithClient(<App />)

    await user.type(await screen.findByLabelText(/owner\/name/i), 'pydantic/pydantic')
    await user.click(screen.getByRole('button', { name: /^add$/i }))

    expect(calls).toContain('POST http://localhost:8000/api/repositories')
  })

  it('explains the format instead of sending a bad request', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({ me: signedIn })
    renderWithClient(<App />)

    await user.type(await screen.findByLabelText(/owner\/name/i), 'pydantic')

    expect(screen.getByText(/use the form owner\/name/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^add$/i })).toBeDisabled()
    expect(calls).not.toContain('POST http://localhost:8000/api/repositories')
  })

  it("surfaces the server's reason for a refusal", async () => {
    const user = userEvent.setup()
    mockApi({
      me: signedIn,
      addRepository: () =>
        new Response(
          JSON.stringify({ detail: 'This version analyses public repositories only.' }),
          { status: 400 }
        ),
    })
    renderWithClient(<App />)

    await user.type(await screen.findByLabelText(/owner\/name/i), 'secret/thing')
    await user.click(screen.getByRole('button', { name: /^add$/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/public repositories only/i)
  })

  it('offers the signed-in user their own repositories', async () => {
    const user = userEvent.setup()
    mockApi({
      me: signedIn,
      suggestions: new Response(
        JSON.stringify([
          { owner: 'octocat', name: 'hello-world', description: null, pushed_at: null },
        ])
      ),
    })
    renderWithClient(<App />)

    await user.click(await screen.findByRole('button', { name: 'octocat/hello-world' }))

    expect(screen.getByLabelText(/owner\/name/i)).toHaveValue('octocat/hello-world')
  })
})

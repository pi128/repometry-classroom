import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { SIGNED_IN, mockApi, renderWithClient } from './test/render'

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

describe('signed out', () => {
  it('offers sign-in rather than an error', async () => {
    mockApi({})
    renderWithClient(<App />)

    const link = await screen.findByRole('link', { name: /sign in with github/i })
    expect(link).toHaveAttribute('href', 'http://localhost:8000/api/auth/login')
  })

  it('says what permission is being asked for', async () => {
    mockApi({})
    renderWithClient(<App />)
    expect(await screen.findByText(/read your profile/i)).toBeInTheDocument()
    expect(screen.getByText(/never writes to github/i)).toBeInTheDocument()
  })

  it('shows a loading state before the session is known', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise(() => {}))
    )
    renderWithClient(<App />)
    expect(screen.getByRole('status')).toHaveTextContent(/checking your session/i)
  })
})

describe('signed in', () => {
  it('shows the login, avatar, and a way out', async () => {
    mockApi({ me: new Response(JSON.stringify(SIGNED_IN)) })
    renderWithClient(<App />)

    expect(await screen.findByText('octocat')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /sign out/i })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /sign in/i })).not.toBeInTheDocument()
  })

  it('does not pretend a dashboard exists', async () => {
    // Phase 2 added repository syncing, so the claim changed from "nothing has
    // been read" to "there is nothing to look at yet". Both are honest; a
    // placeholder chart would not be.
    mockApi({ me: new Response(JSON.stringify(SIGNED_IN)) })
    renderWithClient(<App />)
    expect(await screen.findByText(/not built yet/i)).toBeInTheDocument()
    expect(screen.getByText(/nothing to look at/i)).toBeInTheDocument()
  })

  it('signs out and returns to the signed-out state', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({ me: new Response(JSON.stringify(SIGNED_IN)) })
    renderWithClient(<App />)

    await user.click(await screen.findByRole('button', { name: /sign out/i }))

    expect(await screen.findByRole('link', { name: /sign in with github/i })).toBeInTheDocument()
    expect(calls).toContain('POST http://localhost:8000/api/auth/logout')
  })
})

describe('callback outcomes', () => {
  it('explains a cancelled sign-in without calling it an error', async () => {
    window.history.replaceState({}, '', '/?auth=denied')
    mockApi({})
    renderWithClient(<App />)

    expect(await screen.findByText(/cancelled the github sign-in/i)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('reports a failed sign-in', async () => {
    window.history.replaceState({}, '', '/?auth=failed')
    mockApi({})
    renderWithClient(<App />)
    expect(await screen.findByText(/could not complete the sign-in/i)).toBeInTheDocument()
  })

  it('clears the parameter so a refresh does not replay the message', async () => {
    window.history.replaceState({}, '', '/?auth=denied')
    mockApi({})
    renderWithClient(<App />)

    await screen.findByText(/cancelled the github sign-in/i)
    await waitFor(() => expect(window.location.search).toBe(''))
  })
})

describe('when the API is unreachable', () => {
  it('distinguishes a broken backend from being signed out', async () => {
    mockApi({ me: new Response('', { status: 500 }) })
    renderWithClient(<App />)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/cannot reach the api/i)
    expect(screen.queryByRole('link', { name: /sign in/i })).not.toBeInTheDocument()
  })
})

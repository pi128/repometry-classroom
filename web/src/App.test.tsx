import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import type { ReactElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'

function renderWithClient(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('shows a loading state before the API answers', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise(() => {}))
    )
    renderWithClient(<App />)
    expect(screen.getByRole('status')).toHaveTextContent(/checking the api/i)
  })

  it('shows API and database status once the health check succeeds', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ status: 'ok', database: 'ok' })))
    )
    renderWithClient(<App />)
    expect(await screen.findByText('Database')).toBeInTheDocument()
    expect(screen.getAllByText('ok')).toHaveLength(2)
  })

  it('shows an actionable error rather than an empty panel when the API is down', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('', { status: 503 }))
    )
    renderWithClient(<App />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/cannot reach the api/i)
    expect(alert).toHaveTextContent(/port 8000/i)
  })
})

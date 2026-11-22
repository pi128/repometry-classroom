import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import App from '../App'
import { SIGNED_IN, mockApi } from '../test/render'

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

it.each([401, 404, 503])('protects rendered repository panels after refetch %i', async (status) => {
  window.history.replaceState({}, '', '/?repo=1')
  const { fetchMock } = mockApi({ me: () => new Response(JSON.stringify(SIGNED_IN)) })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>
  )
  await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(7))
  await screen.findByRole('region', { name: 'Commit patterns' })
  await screen.findByText('alice')
  fetchMock.mockImplementation(
    async () => new Response(JSON.stringify({ detail: 'Unavailable' }), { status })
  )
  await act(async () => {
    await client.invalidateQueries({
      predicate: (q) => q.queryKey[0] !== 'me' && q.queryKey[0] !== 'health',
    })
  })
  await waitFor(() => expect(screen.getAllByRole('alert').length).toBeGreaterThan(0))
  if (status === 503) {
    expect(screen.getAllByRole('article')).toHaveLength(7)
    expect(screen.getByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(screen.getByText('alice')).toBeInTheDocument()
  } else {
    expect(screen.queryAllByRole('article')).toHaveLength(0)
    expect(screen.queryByRole('list', { name: 'Headline figures' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'pydantic/pydantic' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Commit patterns' })).not.toBeInTheDocument()
    expect(screen.queryByText('alice')).not.toBeInTheDocument()
  }
})

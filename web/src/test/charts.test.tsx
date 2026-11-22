import { screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import App from '../App'
import { REPOSITORY, SIGNED_IN, mockApi, renderWithClient } from './render'

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState({}, '', '/')
})

// Recharts warns "The width(0) and height(0) of chart should be greater than 0"
// when a chart is drawn into a box with no size, which is every chart in jsdom
// unless the test setup gives them one. Hundreds of those lines used to bury
// real failures in the test output.
it('draws every chart on the repository page without a zero-size warning', async () => {
  const logged: string[] = []
  for (const method of ['warn', 'error', 'log'] as const) {
    vi.spyOn(console, method).mockImplementation((...args: unknown[]) => {
      logged.push(args.map(String).join(' '))
    })
  }
  window.history.replaceState({}, '', '/?repo=1')
  mockApi({
    me: () => new Response(JSON.stringify(SIGNED_IN)),
    repositories: () => new Response(JSON.stringify([REPOSITORY])),
  })
  renderWithClient(<App />)

  expect(await screen.findAllByRole('article')).toHaveLength(7)
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(logged.filter((line) => line.includes('width(0) and height(0)'))).toEqual([])
})

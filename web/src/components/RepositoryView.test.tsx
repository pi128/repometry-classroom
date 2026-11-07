import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { OVERVIEW, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

function open() {
  window.history.replaceState({}, '', '/?repo=1')
}

describe('repository summary', () => {
  it('shows the facts, linked name, topics, and freshness', async () => {
    open()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const heading = await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    expect(within(heading).getByRole('link')).toHaveAttribute(
      'href',
      'https://github.com/pydantic/pydantic'
    )
    expect(screen.getByText('Data validation using Python type hints')).toBeInTheDocument()
    const facts = screen.getByRole('list', { name: 'Repository facts' })
    expect(within(facts).getByText('25k')).toBeInTheDocument()
    expect(within(facts).getByText(/open issues \+ PRs/)).toBeInTheDocument()
    expect(within(facts).getByText('MIT')).toBeInTheDocument()
    expect(screen.getByText('validation')).toBeInTheDocument()
  })

  it('shows a dash with a reason for a missing fact', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({ ...OVERVIEW, summary: { ...OVERVIEW.summary, license_spdx: null } })
      ),
    })
    renderWithClient(<App />)
    const license = await screen.findByTitle('No license detected')
    expect(license).toHaveTextContent('n/a')
  })

  it('marks an archived repository', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({ ...OVERVIEW, summary: { ...OVERVIEW.summary, archived: true } })
      ),
    })
    renderWithClient(<App />)
    expect(await screen.findByText('Archived')).toBeInTheDocument()
  })
})

describe('language bar', () => {
  it('lists languages with percentages and folds the tail into Other', async () => {
    open()
    mockApi({ me: signedIn })
    renderWithClient(<App />)
    const languages = await screen.findByRole('region', { name: 'Languages' })
    expect(within(languages).getByText('Python')).toBeInTheDocument()
    expect(within(languages).getByText('97.0%')).toBeInTheDocument()
    expect(within(languages).getByText('Other')).toBeInTheDocument()
    expect(within(languages).queryByText('Makefile')).not.toBeInTheDocument()
  })

  it('says why there are no languages', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({
          ...OVERVIEW,
          languages: { items: [], total_bytes: 0, unavailable: 'not_synced' },
        })
      ),
    })
    renderWithClient(<App />)
    const languages = await screen.findByRole('region', { name: 'Languages' })
    expect(within(languages).getByText(/not synced yet/i)).toBeInTheDocument()
  })
})

describe('independent sections', () => {
  it('keeps the metrics when the summary fails', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: () => new Response(JSON.stringify({ detail: 'boom' }), { status: 500 }),
    })
    renderWithClient(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent(/summary/i)
    expect(await screen.findAllByRole('article')).toHaveLength(7)
  })
})

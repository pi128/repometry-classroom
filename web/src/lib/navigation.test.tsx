import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { REPOSITORY, SIGNED_IN, mockApi, renderWithClient } from '../test/render'
import { isInAppClick } from './navigation'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))
const repositories = () => new Response(JSON.stringify([REPOSITORY]))

beforeEach(() => {
  // jsdom has no scrolling; navigate() scrolls a new page to the top.
  vi.stubGlobal('scrollTo', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

function link(href: string, attrs: Record<string, string> = {}): HTMLAnchorElement {
  const a = document.createElement('a')
  a.setAttribute('href', href)
  for (const [k, v] of Object.entries(attrs)) a.setAttribute(k, v)
  document.body.appendChild(a)
  return a
}

const click = (init: MouseEventInit = {}) =>
  new MouseEvent('click', { button: 0, bubbles: true, cancelable: true, ...init })

describe('in-app navigation', () => {
  it('opens a repository without reloading the page, and comes back the same way', async () => {
    // jsdom does not follow links, so the repository page can only appear here
    // if the click was handled in the app.
    mockApi({ me: signedIn, repositories })
    const user = userEvent.setup()
    renderWithClient(<App />)

    await user.click(await screen.findByRole('link', { name: /view metrics/i }))
    expect(window.location.search).toBe('?repo=1')
    expect(await screen.findByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /all repositories/i }))
    expect(window.location.search).toBe('')
    expect(await screen.findByRole('link', { name: /view metrics/i })).toBeInTheDocument()
  })

  it('follows the browser back button', async () => {
    mockApi({ me: signedIn, repositories })
    const user = userEvent.setup()
    renderWithClient(<App />)

    await user.click(await screen.findByRole('link', { name: /view metrics/i }))
    await screen.findByRole('heading', { name: 'pydantic/pydantic' })

    window.history.replaceState({}, '', '/')
    window.dispatchEvent(new PopStateEvent('popstate'))
    expect(await screen.findByRole('link', { name: /view metrics/i })).toBeInTheDocument()
  })

  it('handles plain clicks on links to the list or a repository', () => {
    expect(isInAppClick(click(), link('?repo=4'))).toBe(true)
    expect(isInAppClick(click(), link('/'))).toBe(true)
  })

  it('leaves new-tab clicks, anchors, targets, other sites and the API to the browser', () => {
    expect(isInAppClick(click({ metaKey: true }), link('?repo=4'))).toBe(false)
    expect(isInAppClick(click({ ctrlKey: true }), link('?repo=4'))).toBe(false)
    expect(isInAppClick(click({ button: 1 }), link('?repo=4'))).toBe(false)
    expect(isInAppClick(click(), link('#activity'))).toBe(false)
    expect(isInAppClick(click(), link('?repo=4', { target: '_blank' }))).toBe(false)
    expect(isInAppClick(click(), link('https://github.com/encode/httpx'))).toBe(false)
    expect(isInAppClick(click(), link('/api/auth/login'))).toBe(false)
  })
})

import { useEffect, useSyncExternalStore } from 'react'

/*
 * In-app navigation without a router. The app has two places, the list and one
 * repository (`?repo=<id>`), and plain links between them. A full page load for
 * each click threw the query cache away, re-checked the session, refetched
 * everything, and replayed the sidebar's entrance. Here same-origin links to
 * another page of the app become a history push instead, so only the page
 * content changes.
 */

const CHANGE = 'repometry:navigate'

function subscribe(onChange: () => void): () => void {
  window.addEventListener('popstate', onChange)
  window.addEventListener(CHANGE, onChange)
  return () => {
    window.removeEventListener('popstate', onChange)
    window.removeEventListener(CHANGE, onChange)
  }
}

/** The current `?repo=` value as a repository id, or null on the list. */
export function useRepoParam(): number | null {
  const search = useSyncExternalStore(subscribe, () => window.location.search)
  const repo = new URLSearchParams(search).get('repo')
  return repo !== null && /^\d+$/.test(repo) ? Number(repo) : null
}

export function navigate(href: string): void {
  const url = new URL(href, window.location.href)
  if (url.pathname + url.search === window.location.pathname + window.location.search) return
  window.history.pushState({}, '', url)
  // A new page starts at the top; the old scroll position belongs to the old page.
  window.scrollTo({ top: 0, behavior: 'instant' })
  window.dispatchEvent(new Event(CHANGE))
}

/**
 * Whether a click on this link should stay in the app: a plain left click on a
 * same-origin link to a different page. Modified clicks (new tab), downloads,
 * targets, and in-page `#anchors` keep the browser's own behaviour.
 */
export function isInAppClick(event: MouseEvent, anchor: HTMLAnchorElement): boolean {
  if (event.defaultPrevented || event.button !== 0) return false
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false
  if (anchor.target && anchor.target !== '_self') return false
  if (anchor.hasAttribute('download')) return false
  const raw = anchor.getAttribute('href')
  if (!raw || raw.startsWith('#')) return false
  const url = new URL(anchor.href)
  if (url.origin !== window.location.origin) return false
  // The API's own routes (sign in, sign out) are real navigations.
  if (url.pathname.startsWith('/api')) return false
  return url.pathname === '/' || url.pathname === window.location.pathname
}

/** Installs the link interception for the whole document. Call once, at the root. */
export function useInAppLinks(): void {
  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      const anchor = (event.target as Element | null)?.closest?.('a')
      if (!anchor || !isInAppClick(event, anchor)) return
      event.preventDefault()
      navigate(anchor.href)
    }
    document.addEventListener('click', onClick)
    return () => document.removeEventListener('click', onClick)
  }, [])
}

/** The current `?class=` value as a class id, or null when no class is open. */
export function useClassParam(): number | null {
  const search = useSyncExternalStore(subscribe, () => window.location.search)
  const value = new URLSearchParams(search).get('class')
  return value !== null && /^\d+$/.test(value) ? Number(value) : null
}

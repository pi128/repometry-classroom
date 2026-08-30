/**
 * The only place the browser learns the API's address.
 *
 * The browser never talks to GitHub directly and never holds a GitHub token;
 * everything goes through our API, which holds the token server-side. Sign-in is
 * a full-page navigation rather than a fetch, because the flow ends in a redirect
 * to github.com that only the browser can follow.
 */
export const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export interface Health {
  status: string
  database: string
}

export interface Me {
  login: string
  avatar_url: string | null
  scopes: string | null
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export async function fetchHealth(): Promise<Health> {
  const response = await fetch(`${API_BASE_URL}/healthz`, { credentials: 'include' })
  if (!response.ok) {
    throw new ApiError(`API returned ${response.status}`, response.status)
  }
  return (await response.json()) as Health
}

/**
 * Who is signed in, or null.
 *
 * A 401 is the expected answer to "who am I?" when nobody is signed in, so it
 * returns null rather than throwing. Treating it as an error would put the
 * signed-out state -- the state every first-time visitor is in -- behind an
 * error banner.
 */
export async function fetchMe(): Promise<Me | null> {
  const response = await fetch(`${API_BASE_URL}/api/me`, { credentials: 'include' })
  if (response.status === 401) return null
  if (!response.ok) {
    throw new ApiError(`Could not load your account (${response.status})`, response.status)
  }
  return (await response.json()) as Me
}

export async function signOut(): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/auth/logout`, {
    method: 'POST',
    credentials: 'include',
  })
  if (!response.ok) {
    throw new ApiError(`Sign out failed (${response.status})`, response.status)
  }
}

/** Where the "Sign in with GitHub" link points. */
export function signInUrl(redirectTo?: string): string {
  const url = new URL('/api/auth/login', API_BASE_URL)
  if (redirectTo) url.searchParams.set('redirect_to', redirectTo)
  return url.toString()
}

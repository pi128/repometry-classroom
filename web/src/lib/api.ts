/**
 * The only place the browser learns the API's address.
 *
 * The browser never talks to GitHub directly and never holds a GitHub token;
 * everything goes through our API, which holds the token server-side.
 */
export const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export interface Health {
  status: string
  database: string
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

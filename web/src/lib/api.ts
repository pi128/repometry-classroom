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

export interface Repository {
  id: number
  owner: string
  name: string
  default_branch: string
  last_synced_at: string | null
  latest_sync?: SyncRun | null
}

export interface SyncRun {
  id: number
  trigger: string
  status: string
  started_at: string
  finished_at: string | null
  error: string | null
  stats: {
    requests?: number
    not_modified?: number
    cache_hit_rate?: number
    truncated?: string[]
    resources?: Record<string, Record<string, unknown>>
  }
}

export interface Suggestion {
  owner: string
  name: string
  description: string | null
  pushed_at: string | null
}

async function json<T>(response: Response, what: string): Promise<T> {
  if (!response.ok) {
    let detail = `${response.status}`
    try {
      const body = (await response.json()) as { detail?: string }
      if (body.detail) detail = body.detail
    } catch {
      // A non-JSON error body is still an error; the status carries enough.
    }
    throw new ApiError(`${what}: ${detail}`, response.status)
  }
  return (await response.json()) as T
}

export async function fetchRepositories(signal?: AbortSignal): Promise<Repository[]> {
  const response = await fetch(`${API_BASE_URL}/api/repositories`, {
    credentials: 'include',
    signal: signal ?? null,
  })
  return json<Repository[]>(response, 'Could not load repositories')
}

export async function fetchSuggestions(): Promise<Suggestion[]> {
  const response = await fetch(`${API_BASE_URL}/api/repositories/suggestions`, {
    credentials: 'include',
  })
  return json<Suggestion[]>(response, 'Could not load suggestions')
}

export async function addRepository(owner: string, name: string): Promise<Repository> {
  const response = await fetch(`${API_BASE_URL}/api/repositories`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ owner, name }),
  })
  return json<Repository>(response, 'Could not add repository')
}

export async function syncRepository(id: number): Promise<SyncRun> {
  const response = await fetch(`${API_BASE_URL}/api/repositories/${id}/sync`, {
    method: 'POST',
    credentials: 'include',
  })
  return json<SyncRun>(response, 'Sync failed')
}

export async function fetchSyncRuns(id: number, signal?: AbortSignal): Promise<SyncRun[]> {
  const response = await fetch(`${API_BASE_URL}/api/repositories/${id}/syncs`, {
    credentials: 'include',
    signal: signal ?? null,
  })
  return json<SyncRun[]>(response, 'Could not load sync history')
}

export type MetricKey =
  | 'cycle_time'
  | 'time_to_first_review'
  | 'review_turnaround'
  | 'pr_size'
  | 'commit_frequency'
  | 'issue_lead_time'
  | 'review_participation'

export type MetricUnit = 'seconds' | 'lines' | 'commits' | 'reviewers'

export interface Summary {
  n: number
  median: number | null
  p75: number | null
  suppressed: boolean
}

export interface WeekSummary extends Summary {
  week: string
}

export interface ReviewerSummary extends Summary {
  login: string
}

export interface Share {
  n: number
  value: number | null
  suppressed: boolean
}

export interface Metric {
  key: MetricKey
  unit: MetricUnit
  summary: Summary
  weekly: WeekSummary[]
  counts: Record<string, number>
  by_reviewer: ReviewerSummary[] | null
  share: Share | null
}

export interface MetricsReport {
  repository_id: number
  owner: string
  name: string
  since: string
  until: string
  last_synced_at: string | null
  metrics: Metric[]
}

/** The last `days` days, ending now. The server echoes the window it used. */
export async function fetchMetrics(
  id: number,
  days: number,
  now: Date = new Date(),
  signal?: AbortSignal
): Promise<MetricsReport> {
  const since = new Date(now.getTime() - days * 86400_000).toISOString()
  const url = new URL(`/api/repositories/${id}/metrics`, API_BASE_URL)
  url.searchParams.set('since', since)
  const response = await fetch(url.toString(), { credentials: 'include', signal: signal ?? null })
  return json<MetricsReport>(response, 'Could not load metrics')
}

export type Unavailable = 'not_synced' | 'empty_repository' | 'too_large' | 'none_detected'

export interface RepoSummary {
  owner: string
  name: string
  description: string | null
  homepage: string | null
  stars: number | null
  forks: number | null
  watchers: number | null
  open_issues_and_prs: number | null
  license_spdx: string | null
  topics: string[]
  archived: boolean | null
  primary_language: string | null
  github_created_at: string | null
  pushed_at: string | null
  last_synced_at: string | null
}

export interface LanguageShare {
  language: string
  bytes: number
  share: number
}

export interface Overview {
  summary: RepoSummary
  languages: { items: LanguageShare[]; total_bytes: number; unavailable: Unavailable | null }
}

export interface AllTimeItem {
  position: number
  login: string | null
  name: string | null
  avatar_url: string | null
  anonymous: boolean
  is_bot: boolean
  contributions: number
}

export interface ActivityCounts {
  commits: number
  prs_opened: number
  prs_merged: number
  reviews: number
}

export interface WindowPerson extends ActivityCounts {
  id: string
  login: string
  avatar_url: string | null
  email_only: boolean
}

export interface ContributorsReport {
  since: string
  until: string
  all_time: {
    items: AllTimeItem[]
    total: number
    anonymous_count: number
    unavailable: Unavailable | null
  }
  window: { people: WindowPerson[]; bot_activity: ActivityCounts }
}

export async function fetchOverview(id: number, signal?: AbortSignal): Promise<Overview> {
  const response = await fetch(`${API_BASE_URL}/api/repositories/${id}/overview`, {
    credentials: 'include',
    signal: signal ?? null,
  })
  return json<Overview>(response, 'Could not load the repository summary')
}

/** Same window as fetchMetrics, so the two sections always describe the same days. */
export async function fetchContributors(
  id: number,
  days: number,
  now: Date = new Date(),
  signal?: AbortSignal
): Promise<ContributorsReport> {
  const since = new Date(now.getTime() - days * 86400_000).toISOString()
  const url = new URL(`/api/repositories/${id}/contributors`, API_BASE_URL)
  url.searchParams.set('since', since)
  const response = await fetch(url.toString(), { credentials: 'include', signal: signal ?? null })
  return json<ContributorsReport>(response, 'Could not load contributors')
}

export interface CommitWeek {
  week: string
  commits: number
  authors: number
}

export interface IssueWeek {
  week: string
  opened: number
  closed: number
  open_at_end: number
}

export interface ActivityReport {
  since: string
  until: string
  commits: { total: number; authors: number; grid: number[][]; weekly: CommitWeek[] }
  issues: {
    opened: number
    closed: number
    open_now: number
    closed_by_reason: Record<string, number>
    weekly: IssueWeek[]
  }
}

/** Same window as fetchMetrics, so every section of a repository page describes the same days. */
export async function fetchActivity(
  id: number,
  days: number,
  now: Date = new Date(),
  signal?: AbortSignal
): Promise<ActivityReport> {
  const url = new URL(`/api/repositories/${id}/activity`, API_BASE_URL)
  url.searchParams.set('since', new Date(now.getTime() - days * 86400_000).toISOString())
  const response = await fetch(url.toString(), { credentials: 'include', signal: signal ?? null })
  return json<ActivityReport>(response, 'Could not load activity')
}

export interface HubFigure {
  median: number | null
  n: number
}

export interface HubRepository {
  id: number
  owner: string
  name: string
  last_synced_at: string | null
  cycle_time: HubFigure
  time_to_first_review: HubFigure
  merged_prs: number
  merged_unreviewed: number
  commits: number
  issues_opened: number
  issues_closed: number
  issues_open: number
  people: number
}

export interface HubReport {
  since: string
  until: string
  totals: {
    repositories: number
    synced: number
    merged_prs: number
    merged_unreviewed: number
    commits: number
    issues_opened: number
    issues_closed: number
    issues_open: number
    people: number
  }
  repositories: HubRepository[]
}

export async function fetchHub(
  days: number,
  now: Date = new Date(),
  signal?: AbortSignal
): Promise<HubReport> {
  const url = new URL('/api/hub', API_BASE_URL)
  url.searchParams.set('since', new Date(now.getTime() - days * 86400_000).toISOString())
  const response = await fetch(url.toString(), { credentials: 'include', signal: signal ?? null })
  return json<HubReport>(response, 'Could not load the overview')
}

// --- classes -----------------------------------------------------------------

export interface Course {
  id: number
  name: string
  repositories: number
  created_at: string
}

export type ImportStatus =
  'added' | 'already_in_class' | 'invalid' | 'not_found' | 'private' | 'error'

export interface ImportLine {
  line: number
  input: string
  status: ImportStatus
  message: string | null
  owner: string | null
  name: string | null
  label: string | null
  repository_id: number | null
}

export interface ImportReport {
  added: number
  results: ImportLine[]
}

export interface CoursePerson {
  identity: string
  login: string
  avatar_url: string | null
  email_only: boolean
  commits: number
  prs_opened: number
  prs_merged: number
  reviews: number
}

export interface CourseRepository extends HubRepository {
  label: string | null
  prs_opened: number
  reviews: number
  contributors: CoursePerson[]
}

export interface CourseHub {
  course: Course
  since: string
  until: string
  repositories: CourseRepository[]
  hidden: number
}

const jsonInit = (method: string, body?: unknown): RequestInit => ({
  method,
  credentials: 'include',
  headers: { 'Content-Type': 'application/json' },
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

export async function fetchCourses(signal?: AbortSignal): Promise<Course[]> {
  const response = await fetch(`${API_BASE_URL}/api/courses`, {
    credentials: 'include',
    signal: signal ?? null,
  })
  return json<Course[]>(response, 'Could not load classes')
}

export async function createCourse(name: string): Promise<Course> {
  const response = await fetch(`${API_BASE_URL}/api/courses`, jsonInit('POST', { name }))
  return json<Course>(response, 'Could not create the class')
}

export async function renameCourse(id: number, name: string): Promise<Course> {
  const response = await fetch(`${API_BASE_URL}/api/courses/${id}`, jsonInit('PATCH', { name }))
  return json<Course>(response, 'Could not rename the class')
}

export async function deleteCourse(id: number): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/courses/${id}`, jsonInit('DELETE'))
  if (!response.ok) await json<unknown>(response, 'Could not delete the class')
}

export async function importToCourse(id: number, text: string): Promise<ImportReport> {
  const response = await fetch(
    `${API_BASE_URL}/api/courses/${id}/import`,
    jsonInit('POST', { text })
  )
  return json<ImportReport>(response, 'Import failed')
}

export async function removeFromCourse(id: number, repositoryId: number): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/api/courses/${id}/repositories/${repositoryId}`,
    jsonInit('DELETE')
  )
  if (!response.ok) await json<unknown>(response, 'Could not remove the repository')
}

export async function fetchCourseHub(
  id: number,
  days: number,
  now: Date = new Date(),
  signal?: AbortSignal
): Promise<CourseHub> {
  const url = new URL(`/api/courses/${id}/hub`, API_BASE_URL)
  url.searchParams.set('since', new Date(now.getTime() - days * 86400_000).toISOString())
  const response = await fetch(url.toString(), { credentials: 'include', signal: signal ?? null })
  return json<CourseHub>(response, 'Could not load the class')
}

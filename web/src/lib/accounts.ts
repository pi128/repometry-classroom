import { API_BASE_URL, ApiError } from './api'

/** One analysed repository inside an account's row. */
export interface AccountRepo {
  name: string
  full_name: string
  html_url: string
  language: string | null
  stars: number
  forks: number
  archived: boolean
  pushed_at: string | null
  /** People who committed, bots left out; null when GitHub will not list them. */
  contributors: number | null
  /** What GET /repos/{owner}/{repo}/contributors lists, bots included. */
  contributors_github?: number | null
  /** Commits by the top 100 contributors. */
  contributions: number
  note: string | null
}

export interface AccountContributor {
  login: string
  avatar_url: string | null
  contributions: number
  repos: number
}

/** One line of the uploaded list: a finished row, a row still being read, or an error. */
export interface AccountRow {
  target: string
  login: string
  pending?: boolean
  error?: string | null
  name?: string | null
  kind?: 'User' | 'Organization' | string
  avatar_url?: string | null
  html_url?: string
  public_repos?: number
  listed_repos?: number
  list_truncated?: boolean
  forks?: number
  analysed_repos?: number
  multi_contributor_repos?: number
  median_contributors?: number | null
  max_contributors?: number | null
  unique_contributors?: number
  total_contributions?: number
  calendar_contributions?: number | null
  languages?: { language: string; repos: number }[]
  top_contributors?: AccountContributor[]
  weekly_commits?: number[] | null
  weekly_repos?: number
  repos?: AccountRepo[]
}

export interface AccountReport {
  id: string
  status: 'running' | 'done' | 'failed'
  error: string | null
  created_at: string
  finished_at: string | null
  max_repos: number
  total: number
  done: number
  rejected: { line: number; text: string; reason: string }[]
  accounts: AccountRow[]
}

async function json<T>(response: Response, what: string): Promise<T> {
  if (!response.ok) {
    let detail = `${response.status}`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // The status is enough.
    }
    throw new ApiError(`${what}: ${detail}`, response.status)
  }
  return (await response.json()) as T
}

export async function startAccountReport(text: string, maxRepos: number): Promise<AccountReport> {
  const response = await fetch(`${API_BASE_URL}/api/accounts/reports`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, max_repos: maxRepos }),
  })
  return json<AccountReport>(response, 'Could not start the report')
}

export async function fetchAccountReport(id: string, signal?: AbortSignal): Promise<AccountReport> {
  const response = await fetch(`${API_BASE_URL}/api/accounts/reports/${encodeURIComponent(id)}`, {
    credentials: 'include',
    signal: signal ?? null,
  })
  return json<AccountReport>(response, 'Could not load the report')
}

/** True for a row that finished without an error. */
export function isReady(row: AccountRow): row is Required<AccountRow> {
  return !row.pending && !row.error
}

/** A spreadsheet cell that cannot run as a formula when the CSV is opened. */
export function csvCell(value: unknown): string {
  if (value === null || value === undefined) return ''
  let text = String(value)
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

function csv(rows: unknown[][]): string {
  return rows.map((r) => r.map(csvCell).join(',')).join('\r\n') + '\r\n'
}

/** One row per account: the figures in the summary table. */
export function accountsCsv(report: AccountReport): string {
  const header = [
    'account',
    'type',
    'public_repos',
    'repos_analysed',
    'repos_with_multiple_contributors',
    'median_contributors_per_repo',
    'max_contributors_per_repo',
    'unique_contributors',
    'contributions_in_analysed_repos',
    'public_contributions_last_year',
    'commits_last_52_weeks',
    'top_languages',
    'most_active_contributors',
    'error',
  ]
  const rows = report.accounts.map((a) => [
    a.target,
    a.kind ?? '',
    a.public_repos ?? '',
    a.analysed_repos ?? '',
    a.multi_contributor_repos ?? '',
    a.median_contributors ?? '',
    a.max_contributors ?? '',
    a.unique_contributors ?? '',
    a.total_contributions ?? '',
    a.calendar_contributions ?? '',
    a.weekly_commits ? a.weekly_commits.reduce((s, n) => s + n, 0) : '',
    (a.languages ?? [])
      .slice(0, 5)
      .map((l) => `${l.language} (${l.repos})`)
      .join('; '),
    (a.top_contributors ?? [])
      .slice(0, 5)
      .map((c) => `${c.login} (${c.contributions})`)
      .join('; '),
    a.pending ? 'not finished' : (a.error ?? ''),
  ])
  return csv([header, ...rows])
}

/** One row per analysed repository, for checking contributor counts. */
export function reposCsv(report: AccountReport): string {
  const header = [
    'account',
    'repository',
    'language',
    'contributors',
    'contributors_github_api',
    'contributions',
    'stars',
    'forks',
    'archived',
    'last_push',
    'note',
  ]
  const rows = report.accounts.flatMap((a) =>
    (a.repos ?? []).map((r) => [
      a.login,
      r.full_name,
      r.language ?? '',
      r.contributors ?? '',
      r.contributors_github ?? '',
      r.contributions,
      r.stars,
      r.forks,
      r.archived ? 'yes' : 'no',
      r.pushed_at ?? '',
      r.note ?? '',
    ])
  )
  return csv([header, ...rows])
}

export function download(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

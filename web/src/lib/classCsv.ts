import type { CourseHub } from './api'

/** One row per student per project, plus a project row for each; opens in any spreadsheet. */
export function classCsv(hub: CourseHub): string {
  const cell = (v: string | number | null) => {
    const s = v === null ? '' : String(v)
    // Leading =,+,-,@ would be read as a formula by spreadsheet apps.
    const safe = /^[=+\-@]/.test(s) ? `'${s}` : s
    return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
  }
  const header = [
    'team',
    'repository',
    'student',
    'commits',
    'prs_opened',
    'prs_merged',
    'reviews',
    'last_synced',
  ]
  const rows: (string | number | null)[][] = [header]
  for (const r of hub.repositories) {
    const repo = `${r.owner}/${r.name}`
    rows.push([
      r.label,
      repo,
      '(whole project)',
      r.commits,
      r.prs_opened,
      r.merged_prs,
      r.reviews,
      r.last_synced_at,
    ])
    for (const p of r.contributors) {
      rows.push([r.label, repo, p.login, p.commits, p.prs_opened, p.prs_merged, p.reviews, null])
    }
  }
  return rows.map((row) => row.map(cell).join(',')).join('\n') + '\n'
}

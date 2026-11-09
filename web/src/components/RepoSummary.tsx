import type { RepoSummary as Summary } from '../lib/api'
import { formatCount } from '../lib/overview'
import { isStale, timeAgo } from '../lib/time'

function Fact({
  label,
  value,
  missing,
  dot,
}: {
  label: string
  value: string | null
  missing: string
  dot: string
}) {
  return (
    <li className="flex items-center gap-1.5">
      <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dot}`} />
      {value === null ? (
        <span title={missing}>n/a</span>
      ) : (
        <span className="font-semibold text-stone-900">{value}</span>
      )}
      <span className="text-stone-600">{label}</span>
    </li>
  )
}

function date(iso: string | null): string | null {
  if (iso === null) return null
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return null
  return parsed.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

export default function RepoSummary({ summary }: { summary: Summary }) {
  const count = (n: number | null) => (n === null ? null : formatCount(n))
  return (
    <section aria-label="Summary" className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-3xl font-semibold tracking-tight">
          <a
            href={`https://github.com/${summary.owner}/${summary.name}`}
            className="hover:underline"
            rel="noreferrer"
            target="_blank"
          >
            {summary.owner}/{summary.name}
          </a>
        </h2>
        {summary.archived && (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
            Archived
          </span>
        )}
      </div>
      {summary.description && <p className="max-w-2xl text-stone-700">{summary.description}</p>}
      <ul aria-label="Repository facts" className="flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
        <Fact
          label="stars"
          value={count(summary.stars)}
          missing="Star count not reported"
          dot="bg-amber-400"
        />
        <Fact
          label="forks"
          value={count(summary.forks)}
          missing="Fork count not reported"
          dot="bg-blue-500"
        />
        <Fact
          label="watchers"
          value={count(summary.watchers)}
          missing="Watcher count not reported"
          dot="bg-violet-500"
        />
        <Fact
          label="open issues + PRs"
          value={count(summary.open_issues_and_prs)}
          missing="Open issue count not reported"
          dot="bg-emerald-500"
        />
        <Fact
          label="license"
          value={summary.license_spdx}
          missing="No license detected"
          dot="bg-pink-500"
        />
        <Fact
          label="created"
          value={date(summary.github_created_at)}
          missing={
            summary.github_created_at === null
              ? 'Creation date not reported'
              : 'Creation date is invalid'
          }
          dot="bg-cyan-500"
        />
        <Fact
          label="last push"
          value={date(summary.pushed_at)}
          missing={summary.pushed_at === null ? 'No pushes recorded' : 'Last push date is invalid'}
          dot="bg-violet-500"
        />
      </ul>
      {summary.topics.length > 0 && (
        <ul aria-label="Topics" className="flex flex-wrap gap-1">
          {summary.topics.map((topic) => (
            <li
              key={topic}
              className="rounded-full border border-violet-200 bg-violet-50/80 px-2.5 py-0.5 text-xs text-violet-800"
            >
              {topic}
            </li>
          ))}
        </ul>
      )}
      <p
        className={`text-sm ${isStale(summary.last_synced_at) ? 'text-amber-800' : 'text-stone-600'}`}
      >
        {summary.last_synced_at === null
          ? 'Never synced. Sync this repository to see its data.'
          : `Data from ${timeAgo(summary.last_synced_at)}`}
      </p>
    </section>
  )
}

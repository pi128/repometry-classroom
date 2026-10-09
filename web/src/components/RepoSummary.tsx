import type { RepoSummary as Summary } from '../lib/api'
import { formatCount } from '../lib/overview'
import { isStale, timeAgo } from '../lib/time'

function Fact({ label, value, missing }: { label: string; value: string | null; missing: string }) {
  return (
    <li className="flex gap-1">
      {value === null ? (
        <span title={missing}>—</span>
      ) : (
        <span className="font-medium text-slate-900">{value}</span>
      )}
      <span className="text-slate-500">{label}</span>
    </li>
  )
}

const date = (iso: string | null) =>
  iso === null
    ? null
    : new Date(iso).toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })

export default function RepoSummary({ summary }: { summary: Summary }) {
  const count = (n: number | null) => (n === null ? null : formatCount(n))
  return (
    <section aria-label="Summary" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-xl font-semibold">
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
      {summary.description && <p className="text-slate-700">{summary.description}</p>}
      <ul aria-label="Repository facts" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <Fact label="stars" value={count(summary.stars)} missing="Star count not reported" />
        <Fact label="forks" value={count(summary.forks)} missing="Fork count not reported" />
        <Fact
          label="watchers"
          value={count(summary.watchers)}
          missing="Watcher count not reported"
        />
        <Fact
          label="open issues + PRs"
          value={count(summary.open_issues_and_prs)}
          missing="Open issue count not reported"
        />
        <Fact label="license" value={summary.license_spdx} missing="No license detected" />
        <Fact
          label="created"
          value={date(summary.github_created_at)}
          missing="Creation date not reported"
        />
        <Fact label="last push" value={date(summary.pushed_at)} missing="No pushes recorded" />
      </ul>
      {summary.topics.length > 0 && (
        <ul aria-label="Topics" className="flex flex-wrap gap-1">
          {summary.topics.map((topic) => (
            <li key={topic} className="rounded-full bg-sky-50 px-2 py-0.5 text-xs text-sky-800">
              {topic}
            </li>
          ))}
        </ul>
      )}
      <p
        className={`text-sm ${isStale(summary.last_synced_at) ? 'text-amber-700' : 'text-slate-500'}`}
      >
        {summary.last_synced_at === null
          ? 'Never synced — sync this repository to see its data'
          : `Data from ${timeAgo(summary.last_synced_at)}`}
      </p>
    </section>
  )
}

import { useState } from 'react'

import { useHub } from '../hooks/useActivity'
import { usePrefetchRepository } from '../hooks/usePrefetchRepository'
import { useRepositories } from '../hooks/useRepositories'
import type { HubRepository } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import { stagger, useCountUp } from '../lib/motion'
import { formatDuration } from '../lib/time'
import { HubSkeleton } from './Placeholders'

/**
 * The management hub: every repository the user tracks, rolled up for one
 * window, then side by side. Read from /api/hub, which uses the same queries as
 * each repository's own page, so the two never disagree.
 */
export default function HubOverview() {
  const [days, setDays] = useState<number>(90)
  const { data, isError, error } = useHub(days)
  // Sized from the repository list when it has arrived (the two load together),
  // so the placeholder table has as many rows as the real one will.
  const repositories = useRepositories().data

  if (isError) {
    return (
      <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
        Could not load the overview: {error.message}
      </p>
    )
  }
  if (!data) {
    if (repositories?.length === 0) return null
    const synced = repositories?.filter((r) => r.last_synced_at !== null).length
    return <HubSkeleton rows={synced ?? 5} />
  }
  if (data.totals.repositories === 0) return null

  const t = data.totals
  const tiles = [
    { label: 'PRs merged', value: t.merged_prs, dot: 'bg-green-500' },
    { label: 'Merged without review', value: t.merged_unreviewed, dot: 'bg-red-500' },
    { label: 'Commits', value: t.commits, dot: 'bg-blue-500' },
    { label: 'Issues closed', value: t.issues_closed, dot: 'bg-violet-500' },
    { label: 'Issues open', value: t.issues_open, dot: 'bg-amber-400' },
    { label: 'People active', value: t.people, dot: 'bg-pink-500' },
  ]
  const synced = data.repositories.filter((r) => r.last_synced_at !== null)
  const maxPrs = Math.max(1, ...synced.map((r) => r.merged_prs))
  const maxCommits = Math.max(1, ...synced.map((r) => r.commits))

  return (
    <section aria-label="Across your repositories" className="space-y-4">
      <div className="enter flex flex-wrap items-end justify-between gap-3" style={stagger(1)}>
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Across your repositories</h2>
          <p className="text-sm text-stone-600">
            {t.synced} of {t.repositories} synced · last {days} days
          </p>
        </div>
        <div role="group" aria-label="Hub window" className="glass flex gap-1 rounded-full p-1">
          {WINDOW_CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={days === choice}
              onClick={() => setDays(choice)}
              className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${
                days === choice
                  ? 'bg-gradient-to-br from-violet-500 to-violet-700 text-[#fff] shadow-md'
                  : 'text-stone-700 hover:bg-white/60'
              }`}
            >
              {choice}d
            </button>
          ))}
        </div>
      </div>

      <ul className="grid grid-cols-2 gap-4 md:grid-cols-3 2xl:grid-cols-6">
        {tiles.map((tile, i) => (
          <li key={tile.label} className="glass lift enter p-4" style={stagger(2 + i)}>
            <p className="flex items-center gap-2 text-sm text-stone-600">
              <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${tile.dot}`} />
              {tile.label}
            </p>
            <p className="mt-1.5 text-3xl font-semibold tracking-tight tabular-nums">
              <Count value={tile.value} />
            </p>
          </li>
        ))}
      </ul>

      {synced.length > 0 && (
        <div className="glass enter overflow-x-auto p-2 sm:p-3" style={stagger(8)}>
          <table className="w-full min-w-[720px] text-sm">
            <caption className="sr-only">Each synced repository in this window</caption>
            <thead>
              <tr className="text-left text-xs text-stone-500">
                <th scope="col" className="px-3 py-2 font-medium">
                  Repository
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  Cycle time
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  First review
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  PRs merged
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Commits
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  Issues closed / open
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  People
                </th>
              </tr>
            </thead>
            <tbody>
              {synced.map((r, i) => (
                <Row key={r.id} repo={r} index={i} maxPrs={maxPrs} maxCommits={maxCommits} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function Row({
  repo,
  index,
  maxPrs,
  maxCommits,
}: {
  repo: HubRepository
  index: number
  maxPrs: number
  maxCommits: number
}) {
  const prefetch = usePrefetchRepository()
  const time = (f: HubRepository['cycle_time']) =>
    f.median === null ? <span className="text-stone-400">n/a</span> : formatDuration(f.median)
  return (
    <tr className="enter border-t border-stone-900/5 hover:bg-white/40" style={stagger(9 + index)}>
      <td className="px-3 py-2.5">
        <a
          href={`?repo=${repo.id}`}
          onPointerEnter={() => prefetch(repo.id)}
          onFocus={() => prefetch(repo.id)}
          className="font-medium text-stone-900 hover:underline"
        >
          {repo.owner}/{repo.name}
        </a>
      </td>
      <td className="px-3 py-2.5 text-right tabular-nums">{time(repo.cycle_time)}</td>
      <td className="px-3 py-2.5 text-right tabular-nums">{time(repo.time_to_first_review)}</td>
      <td className="px-3 py-2.5">
        <InlineBar value={repo.merged_prs} max={maxPrs} colour="bg-green-500" />
      </td>
      <td className="px-3 py-2.5">
        <InlineBar value={repo.commits} max={maxCommits} colour="bg-blue-500" />
      </td>
      <td className="px-3 py-2.5 text-right tabular-nums">
        {repo.issues_closed} / {repo.issues_open}
      </td>
      <td className="px-3 py-2.5 text-right tabular-nums">{repo.people}</td>
    </tr>
  )
}

function InlineBar({ value, max, colour }: { value: number; max: number; colour: string }) {
  return (
    <span className="flex items-center gap-2">
      <span className="h-2 w-20 overflow-hidden rounded-full bg-stone-900/5" aria-hidden="true">
        <span
          className={`grow-x block h-full rounded-full ${colour}`}
          style={{ width: `${(value / max) * 100}%` }}
        />
      </span>
      <span className="tabular-nums">{value}</span>
    </span>
  )
}

function Count({ value }: { value: number }) {
  return <>{Math.round(useCountUp(value))}</>
}

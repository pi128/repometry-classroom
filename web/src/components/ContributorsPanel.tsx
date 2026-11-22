import { useState } from 'react'

import { useContributors } from '../hooks/useContributors'
import type { AllTimeItem, WindowPerson } from '../lib/api'
import { stagger } from '../lib/motion'
import { UNAVAILABLE_TEXT } from '../lib/overview'
import Avatar from './Avatar'

/**
 * Who works on the repository: per person in the window, and GitHub's all-time
 * ranking. Item A in docs/phase-4-handoff.md.
 *
 * Its own query, loading text and error, so a failure here never hides the
 * summary or the metrics above it. No email address is ever shown: the API
 * does not return one.
 */
const TOP = 25

type Column = 'commits' | 'prs_opened' | 'prs_merged' | 'reviews'

const COLUMNS: { key: Column; label: string; colour: string }[] = [
  { key: 'commits', label: 'Commits', colour: 'bg-green-500' },
  { key: 'prs_opened', label: 'PRs opened', colour: 'bg-blue-500' },
  { key: 'prs_merged', label: 'Merged', colour: 'bg-violet-500' },
  { key: 'reviews', label: 'Reviews', colour: 'bg-pink-500' },
]

const total = (p: WindowPerson) => p.commits + p.prs_opened + p.prs_merged + p.reviews

export default function ContributorsPanel({
  repositoryId,
  days,
}: {
  repositoryId: number
  days: number
}) {
  const [tab, setTab] = useState<'window' | 'all'>('window')
  const { data, isPending, isError, error } = useContributors(repositoryId, days)

  return (
    <section
      aria-label="Contributors"
      className="glass enter scroll-mt-24 p-5 sm:p-6"
      id="team"
      style={stagger(2)}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold tracking-tight">Contributors</h2>
        <div
          role="tablist"
          aria-label="Contributors view"
          className="flex gap-1 rounded-full bg-stone-900/5 p-1"
        >
          {(
            [
              ['window', 'In this window'],
              ['all', 'All time'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${
                tab === key
                  ? 'bg-gradient-to-br from-violet-500 to-violet-700 text-[#fff] shadow-md'
                  : 'text-stone-600 hover:bg-white/60'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {isPending && (
        <p role="status" className="mt-4 text-sm text-stone-600">
          Loading contributors…
        </p>
      )}
      {isError && (
        <p role="alert" className="mt-4 rounded-xl bg-red-50/70 px-4 py-3 text-sm text-red-800">
          Could not load contributors: {error.message}
        </p>
      )}
      {data && tab === 'window' && (
        <WindowTable people={data.window.people} bots={data.window.bot_activity} />
      )}
      {data && tab === 'all' && <AllTimeList report={data.all_time} />}
    </section>
  )
}

function WindowTable({
  people,
  bots,
}: {
  people: WindowPerson[]
  bots: { commits: number; prs_opened: number; prs_merged: number; reviews: number }
}) {
  const [sortBy, setSortBy] = useState<Column | 'total'>('total')
  const [showAll, setShowAll] = useState(false)

  const value = (p: WindowPerson) => (sortBy === 'total' ? total(p) : p[sortBy])
  const sorted = [...people].sort((a, b) => value(b) - value(a) || a.login.localeCompare(b.login))
  const shown = showAll ? sorted : sorted.slice(0, TOP)
  const max = Math.max(1, ...people.map(total))
  const anyBots = bots.commits + bots.prs_opened + bots.prs_merged + bots.reviews > 0

  return (
    <div className="mt-4">
      {people.length === 0 ? (
        <p className="text-sm text-stone-600">No human activity in this window.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <caption className="sr-only">Activity per person in this window</caption>
            <thead>
              <tr className="text-left text-xs text-stone-500">
                <th scope="col" className="py-2 pr-3 font-medium">
                  Person
                </th>
                {COLUMNS.map((c) => (
                  <th key={c.key} scope="col" className="px-2 py-2 text-right font-medium">
                    <button
                      type="button"
                      onClick={() => setSortBy(c.key)}
                      aria-pressed={sortBy === c.key}
                      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 hover:bg-white/60 ${
                        sortBy === c.key ? 'font-semibold text-stone-900' : ''
                      }`}
                    >
                      <span aria-hidden="true" className={`h-2 w-2 rounded-full ${c.colour}`} />
                      {c.label}
                    </button>
                  </th>
                ))}
                <th scope="col" className="w-40 py-2 pl-3 font-medium">
                  <span className="sr-only">Share of activity</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((p, i) => (
                <tr
                  key={p.id}
                  className="enter border-t border-stone-900/5"
                  style={stagger(Math.min(i, 12))}
                >
                  <td className="py-2.5 pr-3">
                    <span className="flex items-center gap-2.5">
                      <Avatar login={p.login} url={p.avatar_url} />
                      <span className="font-medium text-stone-900">{p.login}</span>
                      {p.email_only && (
                        <span className="rounded-full border border-amber-300 bg-amber-50/70 px-2 py-0.5 text-[11px] text-amber-700">
                          no GitHub account
                        </span>
                      )}
                    </span>
                  </td>
                  {COLUMNS.map((c) => (
                    <td key={c.key} className="px-2 py-2.5 text-right text-stone-700 tabular-nums">
                      {p[c.key]}
                    </td>
                  ))}
                  <td className="py-2.5 pl-3" aria-hidden="true">
                    <span className="flex h-2 overflow-hidden rounded-full bg-stone-900/5">
                      {COLUMNS.map((c) => (
                        <span
                          key={c.key}
                          className={`grow-x ${c.colour}`}
                          style={{ width: `${(p[c.key] / max) * 100}%` }}
                        />
                      ))}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {people.length > TOP && !showAll && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="btn-glass mt-3 px-4 py-1.5 text-sm"
        >
          Show all {people.length}
        </button>
      )}
      {anyBots && (
        <p className="mt-3 text-xs text-stone-500">
          Bots: {bots.commits} commits, {bots.prs_opened} PRs opened, {bots.prs_merged} merged,{' '}
          {bots.reviews} reviews (excluded)
        </p>
      )}
    </div>
  )
}

function AllTimeList({
  report,
}: {
  report: { items: AllTimeItem[]; anonymous_count: number; unavailable: string | null }
}) {
  const [showAll, setShowAll] = useState(false)

  if (report.items.length === 0 && report.unavailable) {
    return (
      <p className="mt-4 text-sm text-stone-600">
        {UNAVAILABLE_TEXT[report.unavailable as keyof typeof UNAVAILABLE_TEXT] ??
          report.unavailable}
      </p>
    )
  }

  const shown = showAll ? report.items : report.items.slice(0, TOP)
  const top = Math.max(1, ...report.items.map((i) => i.contributions))
  const n = report.anonymous_count

  return (
    <div className="mt-4">
      <p className="text-xs text-stone-500">
        GitHub&rsquo;s ranking, all history. GitHub ranks by commits only.
      </p>
      <ol className="mt-3 space-y-2">
        {shown.map((item, i) => (
          <li
            key={item.position}
            className={`enter flex items-center gap-3 text-sm ${item.is_bot ? 'opacity-50' : ''}`}
            style={stagger(Math.min(i, 12))}
          >
            <span className="w-6 text-right text-xs text-stone-500 tabular-nums">
              {item.position}
            </span>
            <Avatar login={item.login ?? item.name ?? '?'} url={item.avatar_url} />
            <span className="min-w-0 flex-1 truncate">
              <span className="font-medium text-stone-900">{item.login ?? item.name}</span>
              {item.anonymous && (
                <span className="ml-2 rounded-full border border-amber-300 bg-amber-50/70 px-2 py-0.5 text-[11px] text-amber-700">
                  unmatched email
                </span>
              )}
            </span>
            <span
              className="hidden h-2 w-1/3 overflow-hidden rounded-full bg-stone-900/5 sm:block"
              aria-hidden="true"
            >
              <span
                className="grow-x block h-full rounded-full bg-gradient-to-r from-violet-400 to-violet-600"
                style={{ width: `${(item.contributions / top) * 100}%` }}
              />
            </span>
            <span className="w-14 text-right text-stone-700 tabular-nums">
              {item.contributions.toLocaleString('en-US')}
            </span>
          </li>
        ))}
      </ol>
      {report.items.length > TOP && !showAll && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="btn-glass mt-3 px-4 py-1.5 text-sm"
        >
          Show all {report.items.length}
        </button>
      )}
      {n > 0 && (
        <p className="mt-3 text-xs text-stone-500">
          {n} contributor{n === 1 ? '' : 's'} whose commit email GitHub couldn&rsquo;t match to an
          account.
        </p>
      )}
    </div>
  )
}

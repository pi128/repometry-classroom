import { useState } from 'react'

import { useMetrics } from '../hooks/useMetrics'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import { isStale, timeAgo } from '../lib/time'
import MetricCard from './MetricCard'

export default function MetricsView({ repositoryId }: { repositoryId: number }) {
  const [days, setDays] = useState<number>(90)
  const { data, isPending, isError, isFetching, error } = useMetrics(repositoryId, days)

  return (
    <div className="space-y-6">
      <a href="/" className="text-sm text-slate-600 hover:underline">
        &larr; All repositories
      </a>

      <div className="flex items-center gap-3">
        <div role="group" aria-label="Window" className="flex gap-1">
          {WINDOW_CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={days === choice}
              onClick={() => setDays(choice)}
              className={`rounded-md border px-3 py-1 text-sm ${
                days === choice
                  ? 'border-slate-900 bg-slate-900 text-white'
                  : 'border-slate-300 hover:bg-slate-100'
              }`}
            >
              {choice} days
            </button>
          ))}
        </div>
        {data && isFetching && (
          <p role="status" className="text-sm text-slate-500">
            Updating…
          </p>
        )}
      </div>

      {isPending && (
        <p role="status" className="text-slate-600">
          Computing metrics…
        </p>
      )}

      {isError && (
        <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
          {error instanceof ApiError && error.status === 404
            ? 'Repository not found, or not visible to you.'
            : error.message}
        </p>
      )}

      {data && (
        <>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-xl font-semibold">
                {data.owner}/{data.name}
              </h2>
              <p
                className={`text-sm ${isStale(data.last_synced_at) ? 'text-amber-700' : 'text-slate-500'}`}
              >
                {data.last_synced_at === null
                  ? 'Never synced — sync this repository to see its metrics'
                  : `Data from ${timeAgo(data.last_synced_at)}`}
              </p>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {data.metrics.map((metric) => (
              <MetricCard key={metric.key} metric={metric} />
            ))}
          </div>

          <p className="text-xs text-slate-500">
            Medians and 75th percentiles; figures from fewer than five items are not shown. Bots are
            excluded. See docs/metrics.md for every rule.
          </p>
        </>
      )}
    </div>
  )
}

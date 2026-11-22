import { useState } from 'react'

import { useOverview } from '../hooks/useOverview'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import LanguageBar from './LanguageBar'
import MetricsView from './MetricsView'
import RepoSummary from './RepoSummary'

/**
 * One repository: what it is (window-independent), then what happened in the
 * window. Each section has its own query, loading state and error, so one
 * failing never blanks the others (SRS 3.2.7).
 */
export default function RepositoryView({ repositoryId }: { repositoryId: number }) {
  const [days, setDays] = useState<number>(90)
  const overview = useOverview(repositoryId)

  return (
    <div className="space-y-8">
      <a href="/" className="btn-glass px-4 py-1.5 text-sm">
        &larr; All repositories
      </a>

      {overview.isPending && (
        <p role="status" className="text-stone-600">
          Loading repository…
        </p>
      )}
      {overview.isError && (
        <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
          {overview.error instanceof ApiError && overview.error.status === 404
            ? 'Repository not found, or not visible to you.'
            : `Could not load the summary: ${overview.error.message}`}
        </p>
      )}
      {overview.data && (
        <div className="glass grid gap-8 p-6 sm:p-8 lg:grid-cols-[1.4fr_1fr]">
          <RepoSummary summary={overview.data.summary} />
          <LanguageBar languages={overview.data.languages} />
        </div>
      )}

      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Delivery metrics</h2>
          <p className="text-sm text-stone-600">Seven measures of how work moves through review.</p>
        </div>
        <div role="group" aria-label="Window" className="glass flex gap-1 rounded-full p-1">
          {WINDOW_CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={days === choice}
              onClick={() => setDays(choice)}
              className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${
                days === choice
                  ? 'bg-stone-900 text-stone-50 shadow-md'
                  : 'text-stone-700 hover:bg-white/60'
              }`}
            >
              {choice} days
            </button>
          ))}
        </div>
      </div>

      <MetricsView repositoryId={repositoryId} days={days} />
    </div>
  )
}

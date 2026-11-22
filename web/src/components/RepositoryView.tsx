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
      <a href="/" className="text-sm text-slate-600 hover:underline">
        &larr; All repositories
      </a>

      {overview.isPending && (
        <p role="status" className="text-slate-600">
          Loading repository…
        </p>
      )}
      {overview.isError && (
        <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
          {overview.error instanceof ApiError && overview.error.status === 404
            ? 'Repository not found, or not visible to you.'
            : `Could not load the summary: ${overview.error.message}`}
        </p>
      )}
      {overview.data && (
        <>
          <RepoSummary summary={overview.data.summary} />
          <LanguageBar languages={overview.data.languages} />
        </>
      )}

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

      <MetricsView repositoryId={repositoryId} days={days} />
    </div>
  )
}

import { isAccessDenied } from '../hooks/protectedData'
import { useQueryClient } from '@tanstack/react-query'
import { refreshDashboard } from '../hooks/refresh'
import { useSyncHistory, useSyncRepository } from '../hooks/useRepositories'
import { useState } from 'react'

import { useOverview } from '../hooks/useOverview'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import { stagger } from '../lib/motion'
import LanguageBar from './LanguageBar'
import ActivityPanels from './ActivityPanels'
import ContributorsPanel from './ContributorsPanel'
import DeliveryDashboard from './DeliveryDashboard'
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
  const client = useQueryClient()
  const sync = useSyncRepository()
  const history = useSyncHistory(repositoryId)
  const saved = history.data?.[0]
  const run = isAccessDenied(history.error)
    ? undefined
    : saved && (!sync.data || saved.id >= sync.data.id)
      ? saved
      : sync.data

  return (
    <div id="overview" className="scroll-mt-24 space-y-8">
      <a href="/" className="btn-glass px-4 py-1.5 text-sm">
        &larr; All repositories
      </a>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-glass px-4 py-2 text-sm"
          onClick={() => void refreshDashboard(client)}
        >
          Refresh data
        </button>
        <button
          type="button"
          className="btn-accent px-4 py-2 text-sm"
          disabled={sync.isPending}
          onClick={() => sync.mutate(repositoryId)}
        >
          {sync.isPending ? 'Syncing…' : 'Sync now'}
        </button>
        <p className="w-full text-xs text-stone-500">
          Refresh reads saved data. Sync now reads GitHub.
        </p>
        {sync.isError && <p role="alert">{sync.error.message}</p>}
        {run?.status === 'failed' && <p role="alert">Last sync failed: {run.error}</p>}
        {run?.status === 'succeeded' && (run.stats.truncated?.length ?? 0) > 0 && (
          <p role="status" className="w-full text-sm text-amber-900">
            Partial read: some history was not read because a limit was reached.
          </p>
        )}
        {history.isError && <p role="alert">Could not load the latest sync status.</p>}
      </div>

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
        <div className="glass iridescent enter grid gap-8 p-6 sm:p-8 lg:grid-cols-[1.4fr_1fr]">
          <RepoSummary summary={overview.data.summary} />
          <LanguageBar languages={overview.data.languages} />
        </div>
      )}

      <div className="enter flex flex-wrap items-end justify-between gap-4" style={stagger(1)}>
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
                  ? 'bg-gradient-to-br from-violet-500 to-violet-700 text-[#fff] shadow-md shadow-violet-500/40'
                  : 'text-stone-700 hover:bg-white/60'
              }`}
            >
              {choice} days
            </button>
          ))}
        </div>
      </div>

      <DeliveryDashboard repositoryId={repositoryId} days={days} />

      <div id="activity" className="scroll-mt-24">
        <ActivityPanels repositoryId={repositoryId} days={days} />
      </div>

      <ContributorsPanel repositoryId={repositoryId} days={days} />

      <div id="all-metrics" className="scroll-mt-24">
        <h2 className="mb-4 text-xl font-semibold tracking-tight">All seven metrics</h2>
        <MetricsView repositoryId={repositoryId} days={days} />
      </div>
    </div>
  )
}

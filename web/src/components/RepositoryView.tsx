import { isAccessDenied } from '../hooks/protectedData'
import { useState } from 'react'

import { useOverview } from '../hooks/useOverview'
import { useSyncHistory, useSyncOnOpen } from '../hooks/useRepositories'
import { DEFAULT_DAYS } from '../hooks/usePrefetchRepository'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import { timeAgo } from '../lib/time'
import { stagger, useAfterFirstPaint } from '../lib/motion'
import LanguageBar from './LanguageBar'
import ActivityPanels from './ActivityPanels'
import ContributorsPanel from './ContributorsPanel'
import DeliveryDashboard from './DeliveryDashboard'
import MetricsView from './MetricsView'
import RepoSummary from './RepoSummary'
import { SummarySkeleton } from './Placeholders'

/**
 * One repository: what it is (window-independent), then what happened in the
 * window. Each section has its own query, loading state and error, so one
 * failing never blanks the others (SRS 3.2.7).
 */
export default function RepositoryView({ repositoryId }: { repositoryId: number }) {
  const [days, setDays] = useState<number>(DEFAULT_DAYS)
  const overview = useOverview(repositoryId)
  // The last saved run, so a failed or partial sync is still reported after a
  // reload. Hidden when access is denied, so a 404 page shows no stale status.
  const history = useSyncHistory(repositoryId)
  const saved = isAccessDenied(history.error) ? undefined : history.data?.[0]
  // Everything below the dashboard is off screen when the page opens; build it a frame later.
  const below = useAfterFirstPaint()

  // An unknown repository is one problem, not one per section: say it once and
  // leave out the sections that would each repeat the same 404.
  if (overview.error instanceof ApiError && overview.error.status === 404) {
    return (
      <div id="overview" className="scroll-mt-24 space-y-8">
        <a href="/" className="btn-glass px-4 py-1.5 text-sm">
          &larr; All repositories
        </a>
        <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
          Repository not found, or not visible to you.
        </p>
      </div>
    )
  }

  return (
    <div id="overview" className="scroll-mt-24 space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <a href="/" className="btn-glass px-4 py-1.5 text-sm">
          &larr; All repositories
        </a>
        <SyncStatus repositoryId={repositoryId} />
      </div>

      {saved?.status === 'failed' && (
        <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
          Last sync failed: {saved.error}
        </p>
      )}
      {saved?.status === 'succeeded' && (saved.stats.truncated?.length ?? 0) > 0 && (
        <p role="status" className="text-sm text-amber-900">
          Partial read: some history was not read because a limit was reached.
        </p>
      )}
      {history.isError && !isAccessDenied(history.error) && (
        <p role="alert">Could not load the latest sync status.</p>
      )}

      {overview.isPending && (
        <>
          <p role="status" className="sr-only">
            Loading repository…
          </p>
          <SummarySkeleton />
        </>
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

      {below ? (
        <>
          <div id="activity" className="scroll-mt-24">
            <ActivityPanels repositoryId={repositoryId} days={days} />
          </div>

          <ContributorsPanel repositoryId={repositoryId} days={days} />

          <div id="all-metrics" className="scroll-mt-24">
            <h2 className="mb-4 text-xl font-semibold tracking-tight">All seven metrics</h2>
            <MetricsView repositoryId={repositoryId} days={days} />
          </div>
        </>
      ) : (
        // Holds the page's height for the one frame before these sections exist,
        // so the scrollbar does not jump.
        <div aria-hidden="true" className="min-h-screen" />
      )}
    </div>
  )
}

/**
 * Opening the page syncs it; this line says what that sync is doing. Quiet on
 * purpose: the stored data is already on screen, so a sync in progress is
 * news, not a blocker.
 */
function SyncStatus({ repositoryId }: { repositoryId: number }) {
  const { repository, sync } = useSyncOnOpen(repositoryId)
  if (!repository) return null

  const alreadyRunning = sync.error instanceof ApiError && sync.error.status === 409
  const signedOut = sync.error instanceof ApiError && sync.error.status === 401
  const failed = sync.data?.status === 'failed' || (sync.isError && !alreadyRunning)
  const last = repository.last_synced_at
  const ago = last ? timeAgo(last).toLowerCase() : null
  const text =
    sync.isPending || alreadyRunning
      ? 'Checking GitHub for updates…'
      : signedOut
        ? 'Sign in again to sync with GitHub.'
        : failed
          ? `Could not sync with GitHub just now.${ago ? ` Showing data from ${ago}.` : ''}`
          : (sync.data?.stats.truncated?.length ?? 0) > 0
            ? 'Synced, but only part of the history was read (a page limit was reached).'
            : ago
              ? `Up to date with GitHub · synced ${ago}`
              : 'Checking GitHub for updates…'

  return (
    <p
      role="status"
      className={`flex items-center gap-2 text-sm ${failed ? 'text-amber-800' : 'text-stone-600'}`}
    >
      <span
        aria-hidden="true"
        className={`h-1.5 w-1.5 rounded-full ${
          sync.isPending || alreadyRunning
            ? 'animate-pulse bg-violet-500'
            : failed
              ? 'bg-amber-500'
              : 'bg-emerald-500'
        }`}
      />
      {text}
    </p>
  )
}

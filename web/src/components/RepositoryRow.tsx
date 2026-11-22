import { useSyncRepository } from '../hooks/useRepositories'
import type { Repository } from '../lib/api'
import { isStale, timeAgo } from '../lib/time'

/**
 * One repository, with when it was last read and a way to read it again.
 *
 * The freshness label is the important part of this component. The dashboard
 * serves rows from our database rather than from GitHub, so the only thing
 * standing between a viewer and mistaking week-old data for current data is this
 * line — which is why "never synced" and "2 days ago" are called out rather than
 * shown in the same grey as everything else.
 */
export default function RepositoryRow({ repository }: { repository: Repository }) {
  const sync = useSyncRepository()
  const stale = isStale(repository.last_synced_at)
  const run = sync.data

  return (
    <li className="flex flex-col gap-3 rounded-2xl px-4 py-4 transition-colors hover:bg-white/40 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="font-semibold tracking-tight">
          {repository.owner}/{repository.name}
        </p>
        <p className={`mt-0.5 text-sm ${stale ? 'text-amber-800' : 'text-stone-600'}`}>
          {timeAgo(repository.last_synced_at)}
          {repository.last_synced_at === null && ' — no data has been read yet'}
        </p>

        {run?.status === 'failed' && (
          <p role="alert" className="mt-1 max-w-xl text-sm text-red-800">
            Last sync failed: {run.error}
          </p>
        )}
        {run?.status === 'succeeded' && (run.stats.truncated?.length ?? 0) > 0 && (
          <p role="status" className="mt-1 text-sm text-amber-900">
            Partial read: {run.stats.truncated?.length} limit
            {run.stats.truncated?.length === 1 ? '' : 's'} reached, so some history was not read.
          </p>
        )}
        {sync.isError && (
          <p role="alert" className="mt-1 text-sm text-red-700">
            {sync.error.message}
          </p>
        )}
      </div>

      <div className="flex gap-2 self-start sm:self-auto">
        <a href={`?repo=${repository.id}`} className="btn-dark px-4 py-2 text-sm">
          View metrics
        </a>
        <button
          type="button"
          onClick={() => sync.mutate(repository.id)}
          disabled={sync.isPending}
          className="btn-glass px-4 py-2 text-sm"
        >
          {sync.isPending ? 'Syncing…' : 'Sync now'}
        </button>
      </div>
    </li>
  )
}

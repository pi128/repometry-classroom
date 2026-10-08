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
    <li className="flex flex-col gap-3 border-b border-slate-200 py-4 last:border-b-0 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="font-medium">
          {repository.owner}/{repository.name}
        </p>
        <p className={`mt-0.5 text-sm ${stale ? 'text-amber-700' : 'text-slate-500'}`}>
          {timeAgo(repository.last_synced_at)}
          {repository.last_synced_at === null && ' — no data has been read yet'}
        </p>

        {run?.status === 'failed' && (
          <p role="alert" className="mt-1 text-sm text-red-700">
            Last sync failed: {run.error}
          </p>
        )}
        {run?.status === 'succeeded' && (run.stats.truncated?.length ?? 0) > 0 && (
          <p role="status" className="mt-1 text-sm text-amber-800">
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
        <a
          href={`?repo=${repository.id}`}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100"
        >
          View metrics
        </a>
        <button
          type="button"
          onClick={() => sync.mutate(repository.id)}
          disabled={sync.isPending}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50"
        >
          {sync.isPending ? 'Syncing…' : 'Sync now'}
        </button>
      </div>
    </li>
  )
}

import { useSyncRepository } from '../hooks/useRepositories'
import type { Repository } from '../lib/api'
import { stagger } from '../lib/motion'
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
const TILE_COLOURS = ['#f97316', '#3b82f6', '#a855f7', '#10b981', '#ec4899', '#f59e0b', '#06b6d4']

function hash(text: string): number {
  let h = 0
  for (const c of text) h = (h * 31 + c.charCodeAt(0)) >>> 0
  return h
}

export default function RepositoryRow({
  repository,
  index = 0,
}: {
  repository: Repository
  index?: number
}) {
  const sync = useSyncRepository()
  const stale = isStale(repository.last_synced_at)
  const run =
    repository.latest_sync && (!sync.data || repository.latest_sync.id >= sync.data.id)
      ? repository.latest_sync
      : sync.data
  const tile = TILE_COLOURS[hash(repository.owner + repository.name) % TILE_COLOURS.length]
  const status =
    run?.status === 'failed'
      ? { text: 'Failed', cls: 'border-red-300 bg-red-50/70 text-red-600' }
      : run?.status === 'running'
        ? { text: 'Syncing', cls: 'border-blue-300 bg-blue-50/70 text-blue-700' }
        : (run?.stats.truncated?.length ?? 0) > 0
          ? { text: 'Incomplete', cls: 'border-amber-300 bg-amber-50/70 text-amber-700' }
          : repository.last_synced_at === null
            ? { text: 'Not synced', cls: 'border-orange-300 bg-orange-50/70 text-orange-600' }
            : stale
              ? { text: 'Needs sync', cls: 'border-amber-300 bg-amber-50/70 text-amber-700' }
              : { text: 'Up to date', cls: 'border-emerald-300 bg-emerald-50/70 text-emerald-700' }

  return (
    <li
      style={stagger(5 + index)}
      className="enter flex flex-col gap-3 rounded-2xl px-4 py-4 transition-colors hover:bg-white/50 sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex gap-3.5">
        <span
          aria-hidden="true"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-[#fff] shadow-sm"
          style={{ background: tile }}
        >
          {repository.name.slice(0, 2).toUpperCase()}
        </span>
        <div>
          <p className="flex flex-wrap items-center gap-2 font-semibold tracking-tight">
            {repository.owner}/{repository.name}
            <span
              className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${status.cls}`}
            >
              {status.text}
            </span>
          </p>
          <p className={`mt-0.5 text-sm ${stale ? 'text-amber-800' : 'text-stone-600'}`}>
            {timeAgo(repository.last_synced_at)}
            {repository.last_synced_at === null && '. No data has been read yet.'}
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
      </div>

      <div className="flex gap-2 self-start sm:self-auto">
        <a href={`?repo=${repository.id}`} className="btn-accent px-4 py-2 text-sm">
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

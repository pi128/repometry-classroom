import { useMetrics } from '../hooks/useMetrics'
import { ApiError } from '../lib/api'
import MetricCard from './MetricCard'

export default function MetricsView({
  repositoryId,
  days,
}: {
  repositoryId: number
  days: number
}) {
  const { data, isPending, isError, isFetching, error } = useMetrics(repositoryId, days)

  return (
    <section aria-label="Metrics" className="space-y-4">
      {data && isFetching && (
        <p role="status" className="text-sm text-slate-500">
          Updating…
        </p>
      )}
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
    </section>
  )
}

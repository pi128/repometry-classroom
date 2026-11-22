import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import type { Metric } from '../lib/api'
import { METRIC_LABELS, countLabel, formatValue, toChartPoints } from '../lib/metrics'

/**
 * One metric: the figure, its spread and sample size, what was left out, and the trend.
 *
 * A suppressed figure is never drawn as a number, not even a greyed one -- a
 * greyed "2.1 h" still reads as 2.1 hours. Suppressed weeks are gaps in the
 * line, not zeros, for the same reason.
 */
const MAX_REVIEWERS = 5

export default function MetricCard({ metric }: { metric: Metric }) {
  const label = METRIC_LABELS[metric.key]
  const { summary } = metric
  const titleId = `metric-${metric.key}`
  const counts = Object.entries(metric.counts).filter(([, n]) => n > 0)
  const thinReviewers = metric.by_reviewer?.filter((r) => r.suppressed).length ?? 0
  const shownReviewers = (metric.by_reviewer ?? []).filter(
    (r) => !r.suppressed && r.median !== null
  )
  const hiddenReviewers = Math.max(0, shownReviewers.length - MAX_REVIEWERS)

  return (
    <article aria-labelledby={titleId} className="glass lift flex flex-col gap-4 p-6">
      <div>
        <h3 id={titleId} className="text-sm font-semibold text-stone-900">
          {label.title}
        </h3>
        <p className="mt-1 text-xs leading-relaxed text-stone-600">{label.description}</p>
      </div>

      {summary.suppressed || summary.median === null || summary.p75 === null ? (
        <p className="text-sm text-stone-600">Not enough data (n = {summary.n})</p>
      ) : (
        <div>
          <p className="text-4xl font-semibold tracking-tight tabular-nums">
            {formatValue(metric.unit, summary.median)}
          </p>
          <p className="mt-1 text-xs text-stone-600 tabular-nums">
            median · p75 {formatValue(metric.unit, summary.p75)} · n = {summary.n}
          </p>
        </div>
      )}

      {metric.share && (
        <p className="text-sm text-stone-700">
          {metric.share.suppressed || metric.share.value === null
            ? `Share reviewed: not enough data (n = ${metric.share.n})`
            : `${Math.round(metric.share.value * 100)}% of merged pull requests had a review (n = ${metric.share.n})`}
        </p>
      )}

      <div className="h-24" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={toChartPoints(metric.weekly)}>
            <XAxis dataKey="week" hide />
            <YAxis hide domain={[0, 'auto']} />
            <Tooltip
              contentStyle={{
                background: 'rgba(255,255,255,0.85)',
                border: '1px solid rgba(255,255,255,0.9)',
                borderRadius: 12,
                boxShadow: '0 8px 24px -8px rgba(68,44,22,0.35)',
              }}
              formatter={(value) => formatValue(metric.unit, Number(value))}
              labelFormatter={(week) => `Week of ${String(week)}`}
            />
            <Line
              type="monotone"
              dataKey="median"
              stroke="#1c1917"
              strokeWidth={2}
              dot={{ r: 2.5, fill: '#1c1917' }}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>

      {metric.by_reviewer && metric.by_reviewer.some((r) => !r.suppressed) && (
        <table className="text-xs">
          <caption className="sr-only">Turnaround per reviewer</caption>
          <tbody>
            {shownReviewers.slice(0, MAX_REVIEWERS).map((r) => (
              <tr key={r.login}>
                <td className="py-0.5 text-stone-800">{r.login}</td>
                <td className="py-0.5 text-right text-stone-600 tabular-nums">
                  {formatValue(metric.unit, r.median as number)} · n = {r.n}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {hiddenReviewers > 0 && (
        <p className="text-xs text-stone-600">
          and {hiddenReviewers} more reviewer{hiddenReviewers === 1 ? '' : 's'}
        </p>
      )}
      {thinReviewers > 0 && (
        <p className="text-xs text-stone-600">
          {thinReviewers} reviewer{thinReviewers === 1 ? '' : 's'} with fewer than 5 reviews not
          shown.
        </p>
      )}

      {counts.length > 0 && (
        <ul className="mt-auto border-t border-white/60 pt-3 text-xs text-stone-600">
          {counts.map(([key, n]) => (
            <li key={key}>
              {n} {countLabel(key, metric.key)}
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import type { Metric } from '../lib/api'
import { prefersReducedMotion, stagger } from '../lib/motion'
import { chartPalette, useTheme } from '../lib/theme'
import {
  HIGHER_IS_BETTER,
  METRIC_ACCENTS,
  METRIC_LABELS,
  NOUN,
  countLabel,
  formatValue,
  toChartPoints,
  trendOf,
} from '../lib/metrics'

/**
 * One metric: the figure, its spread and sample size, what was left out, and the trend.
 *
 * A suppressed figure is never drawn as a number, not even a greyed one -- a
 * greyed "2.1 h" still reads as 2.1 hours. Suppressed weeks are gaps in the
 * line, not zeros, for the same reason.
 */
const MAX_REVIEWERS = 5

export default function MetricCard({ metric, index = 0 }: { metric: Metric; index?: number }) {
  const label = METRIC_LABELS[metric.key]
  const { summary } = metric
  const titleId = `metric-${metric.key}`
  const counts = Object.entries(metric.counts).filter(([, n]) => n > 0)
  const thinReviewers = metric.by_reviewer?.filter((r) => r.suppressed).length ?? 0
  const shownReviewers = (metric.by_reviewer ?? []).filter(
    (r) => !r.suppressed && r.median !== null
  )
  const hiddenReviewers = Math.max(0, shownReviewers.length - MAX_REVIEWERS)
  const palette = chartPalette(useTheme().theme)
  const accent = metric.key === 'cycle_time' ? palette.primary : METRIC_ACCENTS[metric.key]
  const trend = trendOf(metric.weekly, HIGHER_IS_BETTER[metric.key])
  const gradientId = `fill-${metric.key}`

  return (
    <article
      id={`card-${metric.key}`}
      aria-labelledby={titleId}
      className="glass lift enter flex scroll-mt-24 flex-col gap-4 p-6"
      style={stagger(index)}
    >
      <div>
        <h3
          id={titleId}
          className="flex items-center gap-2 text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase"
        >
          <span
            aria-hidden="true"
            className="h-2.5 w-2.5 rounded-full"
            style={{ background: accent, boxShadow: `0 0 0 4px ${accent}22` }}
          />
          {label.title}
        </h3>
        <p className="mt-1 text-xs leading-relaxed text-stone-600">{label.description}</p>
      </div>

      {summary.suppressed || summary.median === null || summary.p75 === null ? (
        <p className="text-sm text-stone-600">Not enough data yet ({summary.n} so far)</p>
      ) : (
        <div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="text-4xl font-semibold tracking-tight tabular-nums">
              {formatValue(metric.unit, summary.median)}
            </p>
            {trend && <TrendChip change={trend.change} better={trend.better} />}
          </div>
          <p className="mt-1 text-xs text-stone-600 tabular-nums">
            typical of {summary.n} {NOUN[metric.key]}
          </p>
        </div>
      )}

      {metric.share && (
        <p className="text-sm text-stone-700">
          {metric.share.suppressed || metric.share.value === null
            ? 'Share reviewed: not enough data'
            : `${Math.round(metric.share.value * 100)}% of merged pull requests had a review`}
        </p>
      )}

      <div className="h-24" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={toChartPoints(metric.weekly)}>
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={accent} stopOpacity={0.35} />
                <stop offset="100%" stopColor={accent} stopOpacity={0} />
              </linearGradient>
            </defs>
            <XAxis dataKey="week" hide />
            <YAxis hide domain={[0, 'auto']} />
            <Tooltip
              contentStyle={{
                background: palette.tooltipBg,
                color: palette.tooltipText,
                border: `1px solid ${accent}55`,
                borderRadius: 12,
                boxShadow: '0 8px 24px -8px rgba(76,29,149,0.3)',
              }}
              formatter={(value) => formatValue(metric.unit, Number(value))}
              labelFormatter={(week) => `Week of ${String(week)}`}
            />
            <Area
              type="monotone"
              dataKey="median"
              stroke={accent}
              strokeWidth={2.5}
              fill={`url(#${gradientId})`}
              dot={{ r: 2.5, fill: accent, stroke: accent }}
              activeDot={{ r: 4, fill: accent, stroke: '#fff', strokeWidth: 2 }}
              connectNulls={false}
              isAnimationActive={!prefersReducedMotion()}
              animationDuration={1100}
              animationBegin={150 + index * 70}
            />
          </AreaChart>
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
                  {formatValue(metric.unit, r.median as number)}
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
        <ul className="mt-auto border-t border-stone-900/5 pt-3 text-xs text-stone-600">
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

/** Recent weeks against earlier ones; green when it moved the good way, red when not. */
function TrendChip({ change, better }: { change: number; better: boolean }) {
  const pct = `${Math.abs(change * 100).toFixed(0)}%`
  if (change === 0) {
    return (
      <span className="rounded-full bg-stone-900/5 px-2.5 py-1 text-xs font-semibold text-stone-600">
        flat
      </span>
    )
  }
  const arrow = change > 0 ? '\u2191' : '\u2193'
  return (
    <span
      title="Recent weeks against earlier weeks in this window"
      className={`rounded-full px-2.5 py-1 text-xs font-semibold tabular-nums ${
        better
          ? 'bg-green-500 text-[#fff] shadow-sm shadow-green-500/40'
          : 'bg-red-500 text-[#fff] shadow-sm shadow-red-500/40'
      }`}
    >
      <span aria-hidden="true">{arrow} </span>
      <span className="sr-only">{change > 0 ? 'up' : 'down'} </span>
      {pct}
      <span className="sr-only">{better ? ', better' : ', worse'} than earlier weeks</span>
    </span>
  )
}

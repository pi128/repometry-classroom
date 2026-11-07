import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { useMetrics } from '../hooks/useMetrics'
import type { Metric, MetricKey } from '../lib/api'
import { HIGHER_IS_BETTER, METRIC_LABELS, NOUN, formatValue, trendOf } from '../lib/metrics'
import { prefersReducedMotion, stagger, useCountUp } from '../lib/motion'
import { chartPalette, useTheme } from '../lib/theme'

/**
 * The top of a repository's dashboard: four headline figures, a weekly chart of
 * pull requests and issues, and the facts most worth acting on.
 *
 * Everything is read from the same metrics response the cards below use (one
 * cached query), and it renders nothing until that response arrives -- loading
 * and error states belong to the cards, so they are reported once.
 */
const HEADLINE: MetricKey[] = ['cycle_time', 'time_to_first_review', 'pr_size', 'commit_frequency']

export default function DeliveryDashboard({
  repositoryId,
  days,
}: {
  repositoryId: number
  days: number
}) {
  const { data, isPending } = useMetrics(repositoryId, days)
  if (isPending) return <DashboardSkeleton />
  if (!data) return null

  const byKey = new Map(data.metrics.map((m) => [m.key, m]))
  const headline = HEADLINE.map((k) => byKey.get(k)).filter((m): m is Metric => m !== undefined)

  return (
    <div className="space-y-6">
      <ul aria-label="Headline figures" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {headline.map((m, i) => (
          <KpiCard key={m.key} metric={m} index={i} />
        ))}
      </ul>
      <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
        <WeeklyChart metrics={byKey} />
        <Insights metrics={data.metrics} />
      </div>
    </div>
  )
}

function KpiCard({ metric, index }: { metric: Metric; index: number }) {
  const label = METRIC_LABELS[metric.key]
  const { summary } = metric
  const trend = trendOf(metric.weekly, HIGHER_IS_BETTER[metric.key])
  const shown = !summary.suppressed && summary.median !== null && summary.p75 !== null
  const counted = useCountUp(shown ? (summary.median as number) : 0)

  return (
    <li className="glass lift enter flex flex-col gap-3 p-5" style={stagger(index)}>
      <p className="flex items-center gap-2 text-[15px] font-medium text-stone-800">
        <Chevrons trend={trend} />
        {label.title}
      </p>
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="text-3xl font-semibold tracking-tight tabular-nums">
          {shown ? formatValue(metric.unit, counted) : 'n/a'}
        </span>
        {trend && trend.change !== 0 && (
          <span
            className={`rounded-full px-2.5 py-0.5 text-xs font-semibold text-[#fff] tabular-nums ${
              trend.better ? 'bg-green-500' : 'bg-red-500'
            }`}
          >
            {trend.change > 0 ? '+' : '−'}
            {Math.abs(trend.change * 100).toFixed(0)}%
            <span className="sr-only">
              {trend.better ? ', better' : ', worse'} than earlier weeks
            </span>
          </span>
        )}
      </div>
      <a
        href={`#card-${metric.key}`}
        className="group mt-auto flex items-center justify-between gap-2 rounded-lg border-l-2 border-violet-400 bg-white/50 py-1.5 pr-2 pl-3 text-[13px] text-stone-600 italic hover:bg-white/80"
      >
        <span>{shown ? `From ${summary.n} ${NOUN[metric.key]}` : 'Not enough data yet'}</span>
        <span aria-hidden="true" className="text-stone-400 not-italic group-hover:text-violet-600">
          ›
        </span>
      </a>
    </li>
  )
}

/** Double chevron: green up when the metric improved, red down when it got worse. */
function Chevrons({ trend }: { trend: ReturnType<typeof trendOf> }) {
  const tone =
    !trend || trend.change === 0
      ? 'text-stone-400'
      : trend.better
        ? 'text-green-500'
        : 'text-red-500'
  const up = trend ? trend.better : true
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className={`h-5 w-5 ${tone} ${up ? '' : 'rotate-180'}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M6 13l6-6 6 6M6 19l6-6 6 6" />
    </svg>
  )
}

const DAY = 86_400

function WeeklyChart({ metrics }: { metrics: Map<MetricKey, Metric> }) {
  const p = chartPalette(useTheme().theme)
  const animate = !prefersReducedMotion()
  const cycle = metrics.get('cycle_time')
  const firstReview = metrics.get('time_to_first_review')
  const issues = metrics.get('issue_lead_time')

  const weeks = new Map<string, Record<string, number | null | string>>()
  const row = (week: string) => {
    if (!weeks.has(week)) weeks.set(week, { week })
    return weeks.get(week) as Record<string, number | null | string>
  }
  for (const w of cycle?.weekly ?? []) {
    row(w.week).merged = w.n
    row(w.week).cycle = w.suppressed || w.median === null ? null : w.median / DAY
  }
  for (const w of firstReview?.weekly ?? []) {
    row(w.week).review = w.suppressed || w.median === null ? null : w.median / DAY
  }
  for (const w of issues?.weekly ?? []) row(w.week).issues = w.n
  const data = [...weeks.values()].sort((a, b) => String(a.week).localeCompare(String(b.week)))

  const series = [
    { key: 'merged', label: 'PRs merged', colour: '#22c55e' },
    { key: 'issues', label: 'Issues completed', colour: '#3b82f6' },
    { key: 'cycle', label: 'Cycle time', colour: p.primary },
    { key: 'review', label: 'First review', colour: p.secondary },
  ] as const

  return (
    <section
      aria-label="Weekly flow"
      className="glass enter flex flex-col p-5 sm:p-6"
      style={stagger(4)}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-lg font-semibold tracking-tight">Weekly flow</h3>
      </div>
      <ul
        aria-label="Legend"
        className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm text-stone-600"
      >
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="h-2.5 w-2.5 rounded-full"
              style={{ background: s.colour }}
            />
            {s.label}
          </li>
        ))}
      </ul>
      <div
        className="mt-4 min-h-72 flex-1 rounded-2xl p-3"
        style={{ background: p.plot }}
        aria-hidden="true"
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} barGap={2}>
            <CartesianGrid vertical={false} stroke={p.grid} />
            <XAxis
              dataKey="week"
              tickFormatter={(w: string) =>
                new Date(`${w}T00:00:00`).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                })
              }
              tick={{ fontSize: 11, fill: p.tick }}
              axisLine={false}
              tickLine={false}
              minTickGap={16}
            />
            <YAxis yAxisId="count" hide />
            <YAxis yAxisId="days" orientation="right" hide />
            <Tooltip
              contentStyle={{
                background: p.tooltipBg,
                color: p.tooltipText,
                border: `1px solid ${p.tooltipBorder}`,
                borderRadius: 12,
                boxShadow: '0 10px 30px -10px rgba(76,29,149,0.35)',
                fontSize: 12,
              }}
              labelFormatter={(w) => `Week of ${String(w)}`}
              formatter={(value, name) =>
                ['Cycle time', 'First review'].includes(String(name))
                  ? [`${Number(value).toFixed(1)} d`, name]
                  : [value, name]
              }
            />
            <Legend content={() => null} />
            <Bar
              yAxisId="count"
              dataKey="merged"
              name="PRs merged"
              fill="#22c55e"
              radius={[4, 4, 0, 0]}
              maxBarSize={14}
              isAnimationActive={animate}
              animationDuration={1000}
            />
            <Bar
              yAxisId="count"
              dataKey="issues"
              name="Issues completed"
              fill="#3b82f6"
              radius={[4, 4, 0, 0]}
              maxBarSize={14}
              isAnimationActive={animate}
              animationDuration={1000}
            />
            <Line
              yAxisId="days"
              type="monotone"
              dataKey="cycle"
              name="Cycle time"
              stroke={p.primary}
              strokeWidth={2}
              dot={{ r: 2.5, fill: p.primary }}
              connectNulls={false}
              isAnimationActive={animate}
              animationDuration={1000}
            />
            <Line
              yAxisId="days"
              type="monotone"
              dataKey="review"
              name="First review"
              stroke={p.secondary}
              strokeWidth={2}
              strokeDasharray="4 4"
              dot={{ r: 2.5, fill: p.secondary }}
              connectNulls={false}
              isAnimationActive={animate}
              animationDuration={1000}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </section>
  )
}

interface Insight {
  tone: 'risk' | 'watch' | 'good' | 'info'
  title: string
  text: string
  href: string
}

/**
 * The facts most worth acting on, picked by fixed rules from the counts the API
 * already returns -- no model, no guesses. A rule with nothing to say is skipped.
 */
function Insights({ metrics }: { metrics: Metric[] }) {
  const byKey = new Map(metrics.map((m) => [m.key, m]))
  const out: Insight[] = []
  const first = byKey.get('time_to_first_review')

  const unreviewed = first?.counts.merged_unreviewed ?? 0
  if (unreviewed > 0) {
    out.push({
      tone: 'risk',
      title: 'Merged without review',
      text: `${unreviewed} pull request${unreviewed === 1 ? ' was' : 's were'} merged with no review in this window.`,
      href: '#card-time_to_first_review',
    })
  }
  const waiting = first?.counts.awaiting_first_review ?? 0
  if (waiting > 0) {
    out.push({
      tone: 'watch',
      title: 'Waiting for a reviewer',
      text: `${waiting} open pull request${waiting === 1 ? ' is' : 's are'} still waiting for a first review.`,
      href: '#card-time_to_first_review',
    })
  }

  const moves = metrics
    .map((m) => ({ m, t: trendOf(m.weekly, HIGHER_IS_BETTER[m.key]) }))
    .filter((x) => x.t && x.t.change !== 0)
    .sort((a, b) => Math.abs(b.t!.change) - Math.abs(a.t!.change))
  const biggest = moves[0]
  if (biggest?.t) {
    const pct = Math.abs(biggest.t.change * 100).toFixed(0)
    out.push({
      tone: biggest.t.better ? 'good' : 'risk',
      title: biggest.t.better ? 'Biggest improvement' : 'Biggest slowdown',
      text: `${METRIC_LABELS[biggest.m.key].title} is ${biggest.t.change > 0 ? 'up' : 'down'} ${pct}% in recent weeks.`,
      href: `#card-${biggest.m.key}`,
    })
  }

  const share = byKey.get('review_participation')?.share
  if (share && !share.suppressed && share.value !== null) {
    out.push({
      tone: 'info',
      title: 'Review coverage',
      text: `${Math.round(share.value * 100)}% of merged pull requests had at least one review.`,
      href: '#card-review_participation',
    })
  }

  const style = {
    risk: { icon: '⚠', bar: 'border-red-400 bg-red-50/70', chip: 'text-red-600' },
    watch: { icon: '●', bar: 'border-amber-400 bg-amber-50/70', chip: 'text-amber-500' },
    good: { icon: '▲', bar: 'border-green-400 bg-green-50/70', chip: 'text-green-600' },
    info: { icon: '◆', bar: 'border-violet-400 bg-violet-50/70', chip: 'text-violet-600' },
  }

  return (
    <section
      aria-label="Insights"
      className="glass enter flex flex-col p-5 sm:p-6"
      style={stagger(5)}
    >
      <h3 className="text-lg font-semibold tracking-tight">Insights</h3>
      {out.length === 0 ? (
        <p className="mt-4 text-sm text-stone-600">Nothing stands out in this window.</p>
      ) : (
        <ul className="mt-4 space-y-3">
          {out.slice(0, 4).map((i, n) => (
            <li
              key={i.title}
              className="enter rounded-2xl bg-white/70 p-3.5 shadow-sm"
              style={stagger(6 + n)}
            >
              <p className="flex items-center gap-2 text-sm font-semibold text-stone-800">
                <span aria-hidden="true" className={style[i.tone].chip}>
                  {style[i.tone].icon}
                </span>
                {i.title}
              </p>
              <p
                className={`mt-2 rounded-r-lg border-l-2 px-3 py-2 text-[13px] text-stone-700 italic ${style[i.tone].bar}`}
              >
                {i.text}
              </p>
              <a
                href={i.href}
                className="mt-2 flex items-center justify-between text-xs font-medium text-stone-600 hover:text-violet-700"
              >
                See the metric <span aria-hidden="true">›</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** Placeholder panels in the dashboard's shape, so the page does not jump when data lands. */
function DashboardSkeleton() {
  return (
    <div aria-hidden="true" className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="glass enter overflow-hidden p-5" style={stagger(i)}>
            <div className="skeleton h-4 w-28 rounded-full bg-stone-900/5" />
            <div className="skeleton mt-4 h-8 w-24 rounded-lg bg-stone-900/5" />
            <div className="skeleton mt-4 h-12 rounded-lg bg-stone-900/5" />
          </div>
        ))}
      </div>
      <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
        <div className="glass enter p-6" style={stagger(4)}>
          <div className="skeleton h-5 w-32 rounded-full bg-stone-900/5" />
          <div className="skeleton mt-6 h-72 rounded-2xl bg-stone-900/5" />
        </div>
        <div className="glass enter space-y-3 p-6" style={stagger(5)}>
          <div className="skeleton h-5 w-24 rounded-full bg-stone-900/5" />
          {[0, 1, 2].map((i) => (
            <div key={i} className="skeleton h-24 rounded-2xl bg-stone-900/5" />
          ))}
        </div>
      </div>
    </div>
  )
}

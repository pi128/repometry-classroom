import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { useActivity } from '../hooks/useActivity'
import type { ActivityReport } from '../lib/api'
import { prefersReducedMotion, stagger } from '../lib/motion'
import { chartPalette, useTheme } from '../lib/theme'

/**
 * Commit patterns and the issue lifecycle: the shape over time that the seven
 * single-number metrics leave out. One query, its own loading text and error,
 * so a failure here never hides the rest of the page.
 */
export default function ActivityPanels({
  repositoryId,
  days,
}: {
  repositoryId: number
  days: number
}) {
  const { data, isPending, isError, error } = useActivity(repositoryId, days)

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      {isPending && (
        <p role="status" className="text-sm text-stone-600">
          Loading activity…
        </p>
      )}
      {isError && (
        <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
          Could not load activity: {error.message}
        </p>
      )}
      {data && (
        <>
          <CommitPatterns commits={data.commits} />
          <IssueLifecycle issues={data.issues} />
        </>
      )}
    </div>
  )
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/**
 * The API's grid is in UTC; shift it by the viewer's offset so "9am" means
 * their 9am. Whole hours only: the rare half-hour zones round to the nearest.
 */
function toLocal(grid: number[][]): number[][] {
  const shift = Math.round(-new Date().getTimezoneOffset() / 60)
  const local = Array.from({ length: 7 }, () => Array<number>(24).fill(0))
  grid.forEach((row, d) =>
    row.forEach((count, h) => {
      const at = d * 24 + h + shift
      const wrapped = ((at % 168) + 168) % 168
      const target = local[Math.floor(wrapped / 24)]
      if (target) target[wrapped % 24] = (target[wrapped % 24] ?? 0) + count
    })
  )
  return local
}

const hourLabel = (h: number) =>
  h === 0 ? '12a' : h < 12 ? `${h}a` : h === 12 ? '12p' : `${h - 12}p`

function CommitPatterns({ commits }: { commits: ActivityReport['commits'] }) {
  const p = chartPalette(useTheme().theme)
  const animate = !prefersReducedMotion()
  const grid = toLocal(commits.grid)
  const max = Math.max(1, ...grid.flat())
  let busiest = { d: 0, h: 0, n: 0 }
  grid.forEach((row, d) =>
    row.forEach((n, h) => {
      if (n > busiest.n) busiest = { d, h, n }
    })
  )
  const byDay = grid.map((row) => row.reduce((a, b) => a + b, 0))
  const topDay = byDay.indexOf(Math.max(...byDay))

  return (
    <section aria-label="Commit patterns" className="glass enter p-5 sm:p-6" style={stagger(1)}>
      <h2 className="text-lg font-semibold tracking-tight">Commit patterns</h2>
      <ul className="mt-3 grid grid-cols-3 gap-3 text-sm">
        <Stat label="Commits" value={commits.total} dot="bg-green-500" />
        <Stat label="Authors" value={commits.authors} dot="bg-blue-500" />
        <Stat
          label="Busiest day"
          value={commits.total ? (DAYS[topDay] ?? 'n/a') : 'n/a'}
          dot="bg-violet-500"
        />
      </ul>

      <h3 className="mt-5 text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
        When commits happen (your time)
      </h3>
      <div
        role="img"
        aria-label={
          commits.total
            ? `Most commits land on ${DAYS[busiest.d]} around ${hourLabel(busiest.h)}.`
            : 'No commits in this window.'
        }
        className="mt-2 overflow-x-auto"
      >
        <div className="grid min-w-[420px] grid-cols-[2.25rem_repeat(24,minmax(0,1fr))] gap-[3px]">
          {grid.map((row, d) => (
            <div key={d} className="contents">
              <span className="pr-1 text-right text-[10px] leading-4 text-stone-500">
                {DAYS[d]}
              </span>
              {row.map((n, h) => (
                <span
                  key={h}
                  title={`${DAYS[d]} ${hourLabel(h)}: ${n} commit${n === 1 ? '' : 's'}`}
                  className="enter h-4 rounded-[4px]"
                  style={{
                    ...stagger(Math.floor((d * 24 + h) / 12)),
                    animationDuration: '400ms',
                    background:
                      n === 0
                        ? 'color-mix(in srgb, var(--ink) 6%, transparent)'
                        : `color-mix(in srgb, #22c55e ${Math.round(25 + (n / max) * 75)}%, transparent)`,
                  }}
                />
              ))}
            </div>
          ))}
          <span />
          {Array.from({ length: 24 }, (_, h) => (
            <span key={h} className="text-center text-[9px] text-stone-500">
              {h % 6 === 0 ? hourLabel(h) : ''}
            </span>
          ))}
        </div>
      </div>

      <h3 className="mt-5 text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
        Per week
      </h3>
      <div className="mt-2 h-40" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={commits.weekly}>
            <CartesianGrid vertical={false} stroke={p.grid} />
            <XAxis dataKey="week" hide />
            <YAxis yAxisId="c" hide />
            <YAxis yAxisId="a" orientation="right" hide />
            <Tooltip contentStyle={tooltip(p)} labelFormatter={(w) => `Week of ${String(w)}`} />
            <Bar
              yAxisId="c"
              dataKey="commits"
              name="Commits"
              fill="#22c55e"
              radius={[4, 4, 0, 0]}
              maxBarSize={18}
              isAnimationActive={animate}
              animationDuration={900}
            />
            <Line
              yAxisId="a"
              type="monotone"
              dataKey="authors"
              name="Authors"
              stroke="#3b82f6"
              strokeWidth={2}
              dot={false}
              isAnimationActive={animate}
              animationDuration={1100}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </section>
  )
}

const REASON: Record<string, { label: string; colour: string }> = {
  completed: { label: 'Completed', colour: 'bg-green-500' },
  not_planned: { label: 'Not planned', colour: 'bg-amber-400' },
  duplicate: { label: 'Duplicate', colour: 'bg-stone-400' },
  other: { label: 'Other', colour: 'bg-blue-400' },
}

function IssueLifecycle({ issues }: { issues: ActivityReport['issues'] }) {
  const p = chartPalette(useTheme().theme)
  const animate = !prefersReducedMotion()
  const reasons = Object.entries(issues.closed_by_reason)
  const closedTotal = Math.max(
    1,
    reasons.reduce((a, [, n]) => a + n, 0)
  )

  return (
    <section aria-label="Issue lifecycle" className="glass enter p-5 sm:p-6" style={stagger(2)}>
      <h2 className="text-lg font-semibold tracking-tight">Issue lifecycle</h2>
      <ul className="mt-3 grid grid-cols-3 gap-3 text-sm">
        <Stat label="Opened" value={issues.opened} dot="bg-blue-500" />
        <Stat label="Closed" value={issues.closed} dot="bg-green-500" />
        <Stat label="Open now" value={issues.open_now} dot="bg-violet-500" />
      </ul>

      <ul
        aria-label="Legend"
        className="mt-5 flex flex-wrap gap-x-5 gap-y-2 text-sm text-stone-600"
      >
        <Legend colour="#3b82f6" label="Opened" />
        <Legend colour="#22c55e" label="Closed" />
        <Legend colour={p.primary} label="Still open" />
      </ul>
      <div className="mt-2 h-48" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={issues.weekly} barGap={2}>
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
            <YAxis yAxisId="flow" hide />
            <YAxis yAxisId="open" orientation="right" hide />
            <Tooltip contentStyle={tooltip(p)} labelFormatter={(w) => `Week of ${String(w)}`} />
            <Bar
              yAxisId="flow"
              dataKey="opened"
              name="Opened"
              fill="#3b82f6"
              radius={[4, 4, 0, 0]}
              maxBarSize={12}
              isAnimationActive={animate}
              animationDuration={900}
            />
            <Bar
              yAxisId="flow"
              dataKey="closed"
              name="Closed"
              fill="#22c55e"
              radius={[4, 4, 0, 0]}
              maxBarSize={12}
              isAnimationActive={animate}
              animationDuration={900}
            />
            <Line
              yAxisId="open"
              type="monotone"
              dataKey="open_at_end"
              name="Still open"
              stroke={p.primary}
              strokeWidth={2.5}
              dot={false}
              isAnimationActive={animate}
              animationDuration={1100}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {reasons.length > 0 && (
        <>
          <h3 className="mt-5 text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
            How issues were closed
          </h3>
          <div className="mt-2 flex h-2.5 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
            {reasons.map(([r, n], i) => (
              <span
                key={r}
                className={`grow-x ${REASON[r]?.colour ?? 'bg-stone-400'}`}
                style={{ width: `${(n / closedTotal) * 100}%`, ...stagger(i) }}
              />
            ))}
          </div>
          <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
            {reasons.map(([r, n]) => (
              <li key={r} className="flex items-center gap-1.5 text-stone-700">
                <span
                  aria-hidden="true"
                  className={`h-2.5 w-2.5 rounded-full ${REASON[r]?.colour ?? 'bg-stone-400'}`}
                />
                {REASON[r]?.label ?? r}
                <span className="font-semibold text-stone-900 tabular-nums">{n}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function Stat({ label, value, dot }: { label: string; value: number | string; dot: string }) {
  return (
    <li className="rounded-2xl bg-white/55 px-3 py-2.5">
      <span className="flex items-center gap-1.5 text-xs text-stone-500">
        <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dot}`} />
        {label}
      </span>
      <span className="mt-0.5 block text-xl font-semibold tracking-tight tabular-nums">
        {value}
      </span>
    </li>
  )
}

function Legend({ colour, label }: { colour: string; label: string }) {
  return (
    <li className="flex items-center gap-2">
      <span
        aria-hidden="true"
        className="h-2.5 w-2.5 rounded-full"
        style={{ background: colour }}
      />
      {label}
    </li>
  )
}

function tooltip(p: ReturnType<typeof chartPalette>) {
  return {
    background: p.tooltipBg,
    color: p.tooltipText,
    border: `1px solid ${p.tooltipBorder}`,
    borderRadius: 12,
    fontSize: 12,
  }
}

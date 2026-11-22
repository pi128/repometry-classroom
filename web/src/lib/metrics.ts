import type { MetricKey, MetricUnit, WeekSummary } from './api'
import { formatDuration } from './time'

export const WINDOW_CHOICES = [30, 90, 180] as const

export const METRIC_LABELS: Record<MetricKey, { title: string; description: string }> = {
  cycle_time: {
    title: 'PR cycle time',
    description: 'Ready for review to merged, for merged pull requests.',
  },
  time_to_first_review: {
    title: 'Time to first review',
    description: 'Ready for review to the first review by someone other than the author.',
  },
  review_turnaround: {
    title: 'Review turnaround',
    description: 'From a reviewer being asked to that reviewer answering.',
  },
  pr_size: {
    title: 'PR size',
    description: 'Lines added plus deleted, all files, for merged pull requests.',
  },
  commit_frequency: {
    title: 'Commit frequency',
    description: 'Commits per active author per week on the default branch, merges excluded.',
  },
  issue_lead_time: {
    title: 'Issue lead time',
    description: 'Opened to closed, for issues closed as completed.',
  },
  review_participation: {
    title: 'Review participation',
    description: 'Distinct reviewers per merged pull request.',
  },
}

export const COUNT_LABELS: Record<string, string> = {
  closed_unmerged: 'closed without merging',
  bot_authored: 'opened by bots (excluded)',
  merged_unreviewed: 'merged with no review',
  awaiting_first_review: 'open and waiting for a first review',
  outstanding: 'review requests still unanswered',
  team_requests: 'team or deleted-account review requests (excluded)',
  size_unknown: 'size unknown',
  unattributed: 'commits with no author',
  bot_commits: 'commits by bots (excluded)',
  open: 'still open',
  closed_not_planned: 'closed as not planned',
  closed_duplicate: 'closed as duplicate',
}

/** Where a shared count key means something different, the metric's own wording wins. */
const METRIC_COUNT_LABELS: Record<string, Record<string, string>> = {
  review_turnaround: {
    bot_authored: 'review requests on bot-opened pull requests (excluded)',
  },
}

export function countLabel(key: string, metric?: string): string {
  const known = (metric && METRIC_COUNT_LABELS[metric]?.[key]) ?? COUNT_LABELS[key]
  if (known !== undefined) return known
  if (key.startsWith('closed_'))
    return `closed as ${key.slice('closed_'.length).replace(/_/g, ' ')}`
  return key.replace(/_/g, ' ')
}

export function formatValue(unit: MetricUnit, value: number): string {
  switch (unit) {
    case 'seconds':
      return formatDuration(value)
    case 'lines':
      return `${Math.round(value).toLocaleString('en-US')} lines`
    case 'commits':
      return `${value.toFixed(1)} / week`
    case 'reviewers':
      return `${value.toFixed(1)} reviewers`
  }
}

/** Suppressed weeks become null so the line breaks there instead of dropping to zero. */
export function toChartPoints(weekly: WeekSummary[]): { week: string; median: number | null }[] {
  return weekly.map((w) => ({ week: w.week, median: w.suppressed ? null : w.median }))
}

/** One colour per metric, so a card is recognisable at a glance and in the legend dots. */
export const METRIC_ACCENTS: Record<MetricKey, string> = {
  cycle_time: '#7c3aed',
  time_to_first_review: '#3b82f6',
  review_turnaround: '#a855f7',
  pr_size: '#ec4899',
  commit_frequency: '#10b981',
  issue_lead_time: '#f97316',
  review_participation: '#06b6d4',
}

/** Which way is good. Faster reviews and smaller PRs are better; more participation is better. */
export const HIGHER_IS_BETTER: Record<MetricKey, boolean> = {
  cycle_time: false,
  time_to_first_review: false,
  review_turnaround: false,
  pr_size: false,
  commit_frequency: true,
  issue_lead_time: false,
  review_participation: true,
}

/** Fewer shown weeks than this and a percentage swings on one noisy week. */
export const MIN_TREND_WEEKS = 6

export interface Trend {
  /** Fractional change, e.g. -0.12 for 12% lower. */
  change: number
  better: boolean
}

/**
 * Recent weeks against earlier weeks: the mean of the shown weekly medians in the
 * second half of the window over the first half. Suppressed weeks are skipped, and
 * with fewer than MIN_TREND_WEEKS shown weeks there is no trend to claim.
 */
export function trendOf(weekly: WeekSummary[], higherIsBetter: boolean): Trend | null {
  const shown = weekly.filter((w) => !w.suppressed && w.median !== null)
  if (shown.length < MIN_TREND_WEEKS) return null
  const mid = Math.floor(shown.length / 2)
  const mean = (ws: WeekSummary[]) => ws.reduce((t, w) => t + (w.median as number), 0) / ws.length
  const before = mean(shown.slice(0, mid))
  const after = mean(shown.slice(mid))
  if (before === 0) return null
  const change = (after - before) / before
  if (Math.abs(change) < 0.005) return { change: 0, better: true }
  return { change, better: change > 0 === higherIsBetter }
}

/** What one item in each metric's sample is, for the sentence under its figure. */
export const NOUN: Record<MetricKey, string> = {
  cycle_time: 'merged pull requests',
  time_to_first_review: 'reviewed pull requests',
  review_turnaround: 'answered review requests',
  pr_size: 'merged pull requests',
  commit_frequency: 'author-weeks',
  issue_lead_time: 'completed issues',
  review_participation: 'merged pull requests',
}

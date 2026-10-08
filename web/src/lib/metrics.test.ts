import { describe, expect, it } from 'vitest'

import { countLabel, formatValue, toChartPoints } from './metrics'

describe('formatValue', () => {
  it('formats each unit for a tile', () => {
    expect(formatValue('seconds', 7200)).toBe('2.0 h')
    expect(formatValue('lines', 1234.4)).toBe('1,234 lines')
    expect(formatValue('commits', 2.5)).toBe('2.5 / week')
    expect(formatValue('reviewers', 1)).toBe('1.0 reviewers')
  })
})

describe('toChartPoints', () => {
  it('draws suppressed weeks as gaps, not zeros', () => {
    const points = toChartPoints([
      { week: '2026-08-03', n: 6, median: 10, p75: 20, suppressed: false },
      { week: '2026-08-10', n: 2, median: null, p75: null, suppressed: true },
    ])
    expect(points).toEqual([
      { week: '2026-08-03', median: 10 },
      { week: '2026-08-10', median: null },
    ])
  })
})

describe('countLabel', () => {
  it('names known counts and falls back for closed reasons it has not seen', () => {
    expect(countLabel('closed_unmerged')).toBe('closed without merging')
    expect(countLabel('closed_duplicate')).toBe('closed as duplicate')
    expect(countLabel('closed_something_new')).toBe('closed as something new')
  })

  it('words a shared key per metric, and only where it differs', () => {
    expect(countLabel('bot_authored', 'review_turnaround')).toBe(
      'review requests on bot-opened pull requests (excluded)'
    )
    expect(countLabel('bot_authored', 'cycle_time')).toBe('opened by bots (excluded)')
    expect(countLabel('bot_authored')).toBe('opened by bots (excluded)')
    expect(countLabel('bot_commits')).toBe('commits by bots (excluded)')
  })
})

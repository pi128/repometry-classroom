import { describe, expect, it } from 'vitest'

import type { WeekSummary } from './api'
import { trendOf } from './metrics'

const week = (median: number | null, suppressed = false): WeekSummary => ({
  week: '2026-01-01',
  n: 5,
  median,
  p75: median,
  suppressed,
})

describe('trendOf', () => {
  it('compares recent weeks with earlier ones', () => {
    const t = trendOf([week(10), week(10), week(10), week(5), week(5), week(5)], false)
    expect(t?.change).toBeCloseTo(-0.5)
    expect(t?.better).toBe(true)
  })

  it('calls a rise worse when lower is better', () => {
    expect(trendOf([week(5), week(5), week(5), week(10), week(10), week(10)], false)?.better).toBe(
      false
    )
  })

  it('calls a rise better when higher is better', () => {
    expect(trendOf([week(1), week(1), week(1), week(2), week(2), week(2)], true)?.better).toBe(true)
  })

  it('skips suppressed weeks and claims nothing from too few', () => {
    expect(
      trendOf([week(10), week(10), week(null, true), week(5), week(5), week(5)], false)
    ).toBeNull()
  })
})

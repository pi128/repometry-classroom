import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { Metric } from '../lib/api'
import MetricCard from './MetricCard'

function turnaround(reviewers: number): Metric {
  return {
    key: 'review_turnaround',
    unit: 'seconds',
    summary: { n: 40, median: 3600, p75: 7200, suppressed: false },
    weekly: [],
    counts: { bot_authored: 2 },
    by_reviewer: Array.from({ length: reviewers }, (_, i) => ({
      login: `reviewer${i}`,
      n: 10,
      median: 3600,
      p75: 7200,
      suppressed: false,
    })),
    share: null,
  }
}

describe('MetricCard reviewers', () => {
  it('says how many reviewers it left off past the first five', () => {
    render(<MetricCard metric={turnaround(8)} />)
    expect(screen.getAllByRole('row')).toHaveLength(5)
    expect(screen.getByText('and 3 more reviewers')).toBeInTheDocument()
  })

  it('says nothing when all of them fit', () => {
    render(<MetricCard metric={turnaround(5)} />)
    expect(screen.queryByText(/more reviewer/)).not.toBeInTheDocument()
  })

  it('words bot_authored as review requests on this metric', () => {
    render(<MetricCard metric={turnaround(1)} />)
    expect(
      screen.getByText('2 review requests on bot-opened pull requests (excluded)')
    ).toBeInTheDocument()
  })
})

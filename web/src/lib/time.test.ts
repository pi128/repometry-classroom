import { describe, expect, it } from 'vitest'

import { formatDuration, isStale, timeAgo } from './time'

const NOW = new Date('2026-08-31T12:00:00Z')

describe('timeAgo', () => {
  it('distinguishes never-read from just-read', () => {
    // The whole point of showing this is that stale data is never mistaken for
    // current data, so "never" cannot render as a dash or an empty cell.
    expect(timeAgo(null, NOW)).toBe('Never synced')
    expect(timeAgo('2026-08-31T11:59:30Z', NOW)).toBe('just now')
  })

  it.each([
    ['2026-08-31T11:30:00Z', '30 min ago'],
    ['2026-08-31T11:00:00Z', '1 hour ago'],
    ['2026-08-31T09:00:00Z', '3 hours ago'],
    ['2026-08-30T12:00:00Z', '1 day ago'],
    ['2026-08-25T12:00:00Z', '6 days ago'],
  ])('renders %s as %s', (iso, expected) => {
    expect(timeAgo(iso, NOW)).toBe(expected)
  })

  it('does not report a future timestamp as negative time', () => {
    // Clock skew between the server and the viewer is normal and must not
    // produce "-3 min ago".
    expect(timeAgo('2026-08-31T12:05:00Z', NOW)).toBe('just now')
  })
})

describe('isStale', () => {
  it('treats never-read as stale', () => {
    expect(isStale(null, NOW)).toBe(true)
  })

  it('marks data older than a day', () => {
    expect(isStale('2026-08-31T11:00:00Z', NOW)).toBe(false)
    expect(isStale('2026-08-29T12:00:00Z', NOW)).toBe(true)
  })
})

describe('formatDuration', () => {
  it.each([
    [20, '<1 min'],
    [45 * 60, '45 min'],
    [3.2 * 3600, '3.2 h'],
    [4.1 * 86400, '4.1 d'],
    [0, '<1 min'],
  ])('renders %s seconds as %s', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected)
  })
})

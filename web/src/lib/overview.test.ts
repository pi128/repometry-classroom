import { describe, expect, it } from 'vitest'

import { formatCount, groupLanguages } from './overview'

describe('groupLanguages', () => {
  it('folds languages under 1% into Other, at the end', () => {
    const grouped = groupLanguages([
      { language: 'Python', bytes: 9700, share: 0.97 },
      { language: 'Rust', bytes: 250, share: 0.025 },
      { language: 'Makefile', bytes: 30, share: 0.003 },
      { language: 'Shell', bytes: 20, share: 0.002 },
    ])
    expect(grouped).toEqual([
      { language: 'Python', share: 0.97 },
      { language: 'Rust', share: 0.025 },
      { language: 'Other', share: 0.005 },
    ])
  })

  it('adds no Other when nothing is small', () => {
    expect(groupLanguages([{ language: 'Go', bytes: 1, share: 1 }])).toEqual([
      { language: 'Go', share: 1 },
    ])
  })
})

describe('formatCount', () => {
  it.each([
    [null, 'n/a'],
    [0, '0'],
    [999, '999'],
    [9999, '9999'],
    [10000, '10k'],
    [12345, '12.3k'],
    [999_949, '999.9k'],
    [999_950, '1M'],
    [999_999, '1M'],
    [1_000_000, '1M'],
    [2_500_000, '2.5M'],
  ])('%s → %s', (n, text) => {
    expect(formatCount(n)).toBe(text)
  })
})

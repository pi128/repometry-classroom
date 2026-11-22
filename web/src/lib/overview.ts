import type { LanguageShare, Unavailable } from './api'

/** GitHub's own sidebar folds the long tail the same way. */
export function groupLanguages(
  items: LanguageShare[],
  threshold = 0.01
): { language: string; share: number }[] {
  const kept = items.filter((i) => i.share >= threshold)
  const rest = items.filter((i) => i.share < threshold)
  const grouped = kept.map(({ language, share }) => ({ language, share }))
  if (rest.length > 0) {
    const share = Math.round(rest.reduce((sum, i) => sum + i.share, 0) * 10000) / 10000
    grouped.push({ language: 'Other', share })
  }
  return grouped
}

export function formatCount(n: number | null): string {
  if (n === null) return 'n/a'
  // Promote values that would round to 1000k into the next unit.
  if (n >= 999_950) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1).replace(/\.0$/, '')}k`
  return String(n)
}

export const UNAVAILABLE_TEXT: Record<Unavailable, string> = {
  not_synced: 'Not synced yet. Its first sync is running; this fills in when it finishes.',
  empty_repository: 'This repository is empty.',
  too_large: 'Too many contributors for GitHub to list.',
  none_detected: 'GitHub detected no programming language in this repository.',
}

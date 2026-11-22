/**
 * How long ago something happened, in words.
 *
 * "Never synced" is deliberately its own answer rather than a dash or an empty
 * cell. A repository that has never been read and one read a minute ago must not
 * look alike on the screen: the whole point of showing this is that stale data
 * is never mistaken for current data.
 */
export function timeAgo(iso: string | null, now: Date = new Date()): string {
  if (!iso) return 'Never synced'

  const then = new Date(iso)
  const seconds = Math.round((now.getTime() - then.getTime()) / 1000)

  if (seconds < 0) return 'just now'
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  if (seconds < 86400) {
    const hours = Math.floor(seconds / 3600)
    return `${hours} hour${hours === 1 ? '' : 's'} ago`
  }
  const days = Math.floor(seconds / 86400)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

/** Older than this and the timestamp is called out rather than just shown. */
export const STALE_AFTER_HOURS = 24

export function isStale(iso: string | null, now: Date = new Date()): boolean {
  if (!iso) return true
  return now.getTime() - new Date(iso).getTime() > STALE_AFTER_HOURS * 3600 * 1000
}

/**
 * A duration from the metrics API (always seconds) in the largest sensible unit.
 *
 * One decimal for hours and days: "3.2 h" and "4.1 d" are what a reader compares
 * at a glance, and more precision than that is false confidence in a median.
 */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return '<1 min'
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)} h`
  return `${(seconds / 86400).toFixed(1)} d`
}

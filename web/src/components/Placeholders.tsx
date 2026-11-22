/*
 * Loading placeholders shaped like what they stand in for. Each one takes the
 * space its content will take, so nothing below it is pushed down when the
 * data arrives. The sizes match the real components at their default text
 * size; if one of those changes height, change its placeholder with it.
 */

const bar = 'skeleton rounded-full bg-stone-900/5'

/** The hub: heading row, six figure tiles, then one table row per synced repository. */
export function HubSkeleton({ rows }: { rows: number }) {
  return (
    <section aria-hidden="true" className="space-y-4">
      <div className="flex h-12 flex-wrap items-end justify-between gap-3">
        <div className="space-y-2">
          <div className={`${bar} h-5 w-56`} />
          <div className={`${bar} h-3.5 w-40`} />
        </div>
        <div className={`${bar} h-10 w-52`} />
      </div>
      <ul className="grid grid-cols-2 gap-4 md:grid-cols-3 2xl:grid-cols-6">
        {Array.from({ length: 6 }, (_, i) => (
          <li key={i} className="glass h-24 p-4">
            <div className={`${bar} h-3.5 w-24`} />
            <div className="skeleton mt-3 h-8 w-16 rounded-lg bg-stone-900/5" />
          </li>
        ))}
      </ul>
      {rows > 0 && (
        <div className="glass p-2 sm:p-3">
          <div className="h-8" />
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="flex h-[41px] items-center gap-6 px-3">
              <div className={`${bar} h-3.5 w-40`} />
              <div className={`${bar} ml-auto h-3.5 w-14`} />
              <div className={`${bar} h-3.5 w-14`} />
              <div className={`${bar} h-2 w-28`} />
              <div className={`${bar} h-2 w-28`} />
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

/** The repository list: its heading, then rows the height of a real row. */
export function RepositoryListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <section aria-hidden="true" className="glass p-2 sm:p-3">
      <div className="flex h-[35px] items-center px-4 pt-3 pb-1">
        <div className={`${bar} h-3 w-36`} />
      </div>
      <ul>
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} className="flex h-[78px] items-center gap-3.5 px-4">
            <div className="skeleton h-9 w-9 shrink-0 rounded-xl bg-stone-900/5" />
            <div className="space-y-2">
              <div className={`${bar} h-3.5 w-48`} />
              <div className={`${bar} h-3 w-24`} />
            </div>
            <div className={`${bar} ml-auto h-9 w-28`} />
            <div className={`${bar} h-9 w-24`} />
          </li>
        ))}
      </ul>
    </section>
  )
}

/** A repository's summary card: description and facts on the left, languages on the right. */
export function SummarySkeleton() {
  return (
    <div
      aria-hidden="true"
      className="glass grid min-h-[278px] gap-8 p-6 sm:p-8 lg:grid-cols-[1.4fr_1fr]"
    >
      <div className="space-y-4">
        <div className={`${bar} h-7 w-64`} />
        <div className={`${bar} h-4 w-full max-w-md`} />
        <div className={`${bar} h-4 w-3/4 max-w-sm`} />
        <div className="flex gap-3 pt-4">
          <div className={`${bar} h-8 w-24`} />
          <div className={`${bar} h-8 w-24`} />
          <div className={`${bar} h-8 w-24`} />
        </div>
      </div>
      <div className="space-y-4">
        <div className={`${bar} h-4 w-28`} />
        <div className="skeleton h-3 w-full rounded-full bg-stone-900/5" />
        <div className={`${bar} h-3.5 w-40`} />
        <div className={`${bar} h-3.5 w-32`} />
      </div>
    </div>
  )
}

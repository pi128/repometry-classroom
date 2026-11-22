import type { Overview } from '../lib/api'
import { stagger } from '../lib/motion'
import { UNAVAILABLE_TEXT, groupLanguages } from '../lib/overview'

// Fixed order, not GitHub's per-language colours: those are a 600-entry table
// we would have to ship and keep current, for a bar that only needs contrast.
const COLOURS = [
  'bg-violet-500',
  'bg-blue-500',
  'bg-green-500',
  'bg-pink-500',
  'bg-orange-400',
  'bg-amber-300',
  'bg-stone-400',
]

export default function LanguageBar({ languages }: { languages: Overview['languages'] }) {
  const grouped = groupLanguages(languages.items)
  return (
    <section aria-label="Languages" className="space-y-3 lg:border-l lg:border-stone-900/5 lg:pl-8">
      <h3 className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
        Languages
      </h3>
      {grouped.length === 0 ? (
        <p className="text-sm text-stone-600">
          {UNAVAILABLE_TEXT[languages.unavailable ?? 'none_detected']}
        </p>
      ) : (
        <>
          <div
            className="flex h-3 gap-0.5 overflow-hidden rounded-full bg-white/40"
            aria-hidden="true"
          >
            {grouped.map((l, i) => (
              <span
                key={l.language}
                className={`grow-x ${COLOURS[Math.min(i, COLOURS.length - 1)]}`}
                style={{ width: `${l.share * 100}%`, ...stagger(i) }}
              />
            ))}
          </div>
          <ul className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
            {grouped.map((l, i) => (
              <li key={l.language} className="flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className={`h-2.5 w-2.5 rounded-full ${COLOURS[Math.min(i, COLOURS.length - 1)]}`}
                />
                <span className="text-stone-900">{l.language}</span>
                <span className="ml-auto text-stone-600 tabular-nums">
                  {(l.share * 100).toFixed(1)}%
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

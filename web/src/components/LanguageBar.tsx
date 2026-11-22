import type { Overview } from '../lib/api'
import { UNAVAILABLE_TEXT, groupLanguages } from '../lib/overview'

// Fixed order, not GitHub's per-language colours: those are a 600-entry table
// we would have to ship and keep current, for a bar that only needs contrast.
const COLOURS = [
  'bg-sky-600',
  'bg-emerald-500',
  'bg-amber-500',
  'bg-rose-500',
  'bg-violet-500',
  'bg-teal-400',
  'bg-slate-400',
]

export default function LanguageBar({ languages }: { languages: Overview['languages'] }) {
  const grouped = groupLanguages(languages.items)
  return (
    <section aria-label="Languages" className="space-y-2">
      <h3 className="text-sm font-semibold text-slate-700">Languages</h3>
      {grouped.length === 0 ? (
        <p className="text-sm text-slate-500">
          {UNAVAILABLE_TEXT[languages.unavailable ?? 'none_detected']}
        </p>
      ) : (
        <>
          <div className="flex h-2 overflow-hidden rounded-full bg-slate-200" aria-hidden="true">
            {grouped.map((l, i) => (
              <span
                key={l.language}
                className={COLOURS[Math.min(i, COLOURS.length - 1)]}
                style={{ width: `${l.share * 100}%` }}
              />
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {grouped.map((l, i) => (
              <li key={l.language} className="flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className={`h-2 w-2 rounded-full ${COLOURS[Math.min(i, COLOURS.length - 1)]}`}
                />
                <span className="text-slate-900">{l.language}</span>
                <span className="text-slate-500">{(l.share * 100).toFixed(1)}%</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

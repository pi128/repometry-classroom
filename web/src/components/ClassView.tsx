import { Fragment, useState, type ChangeEvent } from 'react'

import {
  useCourseHub,
  useDeleteCourse,
  useImportToCourse,
  useRemoveFromCourse,
  useRenameCourse,
} from '../hooks/useCourses'
import type { CourseHub, CourseRepository, ImportLine } from '../lib/api'
import { classCsv } from '../lib/classCsv'
import { WINDOW_CHOICES } from '../lib/metrics'
import { navigate } from '../lib/navigation'
import { stagger } from '../lib/motion'
import { formatDuration } from '../lib/time'

/**
 * One class: every student project side by side for a window, each expandable
 * to the people behind it. Counts are observed GitHub activity, the same
 * figures each repository's own page shows -- not a grade, and not effort.
 */
export default function ClassView({ courseId }: { courseId: number }) {
  const [days, setDays] = useState<number>(180)
  const { data, isError, error } = useCourseHub(courseId, days)

  if (isError) {
    return (
      <div className="space-y-4">
        <BackLink />
        <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
          {error.message}
        </p>
      </div>
    )
  }
  if (!data) {
    return (
      <p role="status" className="text-sm text-stone-500">
        Loading the class…
      </p>
    )
  }

  const empty = data.course.repositories === 0
  return (
    <div className="space-y-6">
      <BackLink />
      <ClassHeader hub={data} />
      {!empty && <Totals hub={data} days={days} setDays={setDays} />}
      {!empty && <ProjectTable hub={data} />}
      <ImportBox courseId={courseId} first={empty} />
    </div>
  )
}

function BackLink() {
  return (
    <a href="/" className="text-sm text-stone-600 hover:underline">
      ← All repositories
    </a>
  )
}

function ClassHeader({ hub }: { hub: CourseHub }) {
  const rename = useRenameCourse()
  const remove = useDeleteCourse()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(hub.course.name)

  if (editing) {
    return (
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={async (e) => {
          e.preventDefault()
          if (name.trim()) await rename.mutateAsync({ id: hub.course.id, name: name.trim() })
          setEditing(false)
        }}
      >
        <label htmlFor="class-name" className="sr-only">
          Class name
        </label>
        <input
          id="class-name"
          value={name}
          maxLength={200}
          onChange={(e) => setName(e.target.value)}
          className="rounded-xl border border-stone-900/10 bg-white/70 px-3 py-2 text-2xl font-semibold"
        />
        <button type="submit" className="rounded-xl bg-white/80 px-3 py-2 text-sm shadow-sm">
          Save
        </button>
        <button type="button" onClick={() => setEditing(false)} className="px-3 py-2 text-sm">
          Cancel
        </button>
      </form>
    )
  }

  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">{hub.course.name}</h2>
        <p className="text-sm text-stone-600">
          {hub.course.repositories} {hub.course.repositories === 1 ? 'project' : 'projects'}
          {hub.hidden > 0 && ` · ${hub.hidden} no longer visible on GitHub`}
        </p>
      </div>
      <div className="flex gap-2 text-sm">
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="rounded-xl px-3 py-1.5 text-stone-600 hover:bg-white/60"
        >
          Rename
        </button>
        <button
          type="button"
          onClick={async () => {
            if (!window.confirm(`Delete “${hub.course.name}”? Synced data is kept.`)) return
            await remove.mutateAsync(hub.course.id)
            navigate('/')
          }}
          className="rounded-xl px-3 py-1.5 text-red-700 hover:bg-white/60"
        >
          Delete class
        </button>
      </div>
    </div>
  )
}

function Totals({
  hub,
  days,
  setDays,
}: {
  hub: CourseHub
  days: number
  setDays: (d: number) => void
}) {
  const repos = hub.repositories
  const synced = repos.filter((r) => r.last_synced_at !== null).length
  const sum = (f: (r: CourseRepository) => number) => repos.reduce((a, r) => a + f(r), 0)
  const quiet = repos.filter((r) => r.last_synced_at !== null && r.commits === 0).length
  const tiles = [
    { label: 'Commits', value: sum((r) => r.commits), dot: 'bg-blue-500' },
    { label: 'PRs opened', value: sum((r) => r.prs_opened), dot: 'bg-teal-500' },
    { label: 'PRs merged', value: sum((r) => r.merged_prs), dot: 'bg-green-500' },
    { label: 'Reviews', value: sum((r) => r.reviews), dot: 'bg-violet-500' },
    { label: 'Students active', value: sum((r) => r.people), dot: 'bg-pink-500' },
    { label: 'Projects with no commits', value: quiet, dot: 'bg-amber-400' },
  ]
  return (
    <section aria-label="Class totals" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="text-sm text-stone-600">
          {synced} of {repos.length} synced · last {days} days
        </p>
        <div role="group" aria-label="Class window" className="glass flex gap-1 rounded-full p-1">
          {WINDOW_CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={days === choice}
              onClick={() => setDays(choice)}
              className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${
                days === choice
                  ? 'bg-gradient-to-br from-violet-500 to-violet-700 text-[#fff] shadow-md'
                  : 'text-stone-700 hover:bg-white/60'
              }`}
            >
              {choice}d
            </button>
          ))}
        </div>
      </div>
      <ul className="grid grid-cols-2 gap-4 md:grid-cols-3 2xl:grid-cols-6">
        {tiles.map((tile, i) => (
          <li key={tile.label} className="glass enter p-4" style={stagger(1 + i)}>
            <p className="flex items-center gap-2 text-sm text-stone-600">
              <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${tile.dot}`} />
              {tile.label}
            </p>
            <p className="mt-1.5 text-3xl font-semibold tracking-tight tabular-nums">
              {tile.value}
            </p>
          </li>
        ))}
      </ul>
    </section>
  )
}

function ProjectTable({ hub }: { hub: CourseHub }) {
  const [open, setOpen] = useState<Set<number>>(new Set())
  const removeRepo = useRemoveFromCourse()
  const toggle = (id: number) =>
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const time = (f: CourseRepository['cycle_time']) =>
    f.median === null ? <span className="text-stone-400">n/a</span> : formatDuration(f.median)
  const allOpen = hub.repositories.length > 0 && open.size === hub.repositories.length

  return (
    <section aria-label="Projects" className="glass overflow-x-auto p-2 sm:p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 pt-1 pb-2">
        <h3 className="text-lg font-semibold tracking-tight">Projects</h3>
        <div className="flex gap-2 text-sm">
          <button
            type="button"
            onClick={() =>
              setOpen(allOpen ? new Set() : new Set(hub.repositories.map((r) => r.id)))
            }
            className="rounded-xl px-3 py-1.5 text-stone-700 hover:bg-white/60"
          >
            {allOpen ? 'Collapse all' : 'Show every student'}
          </button>
          <button
            type="button"
            onClick={() => downloadCsv(hub)}
            className="rounded-xl bg-white/80 px-3 py-1.5 text-stone-800 shadow-sm hover:bg-white"
          >
            Export CSV
          </button>
        </div>
      </div>
      <table className="w-full min-w-[880px] text-sm">
        <caption className="sr-only">Each project in this class for the selected window</caption>
        <thead>
          <tr className="text-left text-xs text-stone-500">
            <th scope="col" className="px-3 py-2 font-medium">
              Team / repository
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Commits
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              PRs opened
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              PRs merged
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Reviews
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              First review
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Students
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Synced
            </th>
            <th scope="col" className="px-3 py-2">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {hub.repositories.map((r) => {
            const expanded = open.has(r.id)
            const pending = r.last_synced_at === null
            return (
              <Fragment key={r.id}>
                <tr className="border-t border-stone-900/5 hover:bg-white/40">
                  <td className="px-3 py-2.5">
                    <button
                      type="button"
                      aria-expanded={expanded}
                      aria-label={`${expanded ? 'Hide' : 'Show'} students for ${r.owner}/${r.name}`}
                      onClick={() => toggle(r.id)}
                      className="mr-2 inline-flex h-5 w-5 items-center justify-center rounded text-stone-500 hover:bg-white/80"
                    >
                      {expanded ? '▾' : '▸'}
                    </button>
                    {r.label && (
                      <span className="mr-2 font-semibold text-stone-900">{r.label}</span>
                    )}
                    <a
                      href={`?repo=${r.id}`}
                      className={
                        r.label ? 'text-stone-600 hover:underline' : 'font-medium hover:underline'
                      }
                    >
                      {r.owner}/{r.name}
                    </a>
                  </td>
                  <Num value={r.commits} pending={pending} />
                  <Num value={r.prs_opened} pending={pending} />
                  <Num value={r.merged_prs} pending={pending} />
                  <Num value={r.reviews} pending={pending} />
                  <td className="px-3 py-2.5 text-right tabular-nums">
                    {pending ? '' : time(r.time_to_first_review)}
                  </td>
                  <Num value={r.people} pending={pending} />
                  <td className="px-3 py-2.5 text-right text-xs text-stone-500">
                    {pending ? (
                      <span className="text-amber-700">syncing…</span>
                    ) : (
                      ago(r.last_synced_at)
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    <button
                      type="button"
                      aria-label={`Remove ${r.owner}/${r.name} from this class`}
                      onClick={() => {
                        if (window.confirm(`Remove ${r.owner}/${r.name} from this class?`))
                          removeRepo.mutate({ id: hub.course.id, repositoryId: r.id })
                      }}
                      className="rounded px-1.5 text-stone-400 hover:bg-white/80 hover:text-red-700"
                    >
                      ×
                    </button>
                  </td>
                </tr>
                {expanded && (
                  <tr className="bg-white/30">
                    <td colSpan={9} className="px-3 pt-1 pb-4">
                      <People repo={r} />
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
      <p className="px-3 pt-3 text-xs leading-relaxed text-stone-500">
        Counts are activity observed on GitHub in the window. Work done offline, pair-programmed, or
        committed under an unlinked email may not be attributed to the right person, so treat these
        as a starting point for a conversation, not a grade.
      </p>
    </section>
  )
}

function People({ repo }: { repo: CourseRepository }) {
  if (repo.last_synced_at === null) {
    return <p className="pl-9 text-sm text-stone-500">Waiting for the first sync.</p>
  }
  if (repo.contributors.length === 0) {
    return <p className="pl-9 text-sm text-stone-500">No activity in this window.</p>
  }
  const people = [...repo.contributors].sort(
    (a, b) =>
      b.commits + b.prs_opened + b.reviews - (a.commits + a.prs_opened + a.reviews) ||
      a.login.localeCompare(b.login)
  )
  return (
    <table className="ml-9 w-[calc(100%-2.25rem)] text-sm">
      <caption className="sr-only">
        Students in {repo.label ?? `${repo.owner}/${repo.name}`}
      </caption>
      <thead>
        <tr className="text-left text-xs text-stone-500">
          <th scope="col" className="py-1.5 font-medium">
            Student
          </th>
          <th scope="col" className="py-1.5 text-right font-medium">
            Commits
          </th>
          <th scope="col" className="py-1.5 text-right font-medium">
            PRs opened
          </th>
          <th scope="col" className="py-1.5 text-right font-medium">
            PRs merged
          </th>
          <th scope="col" className="py-1.5 text-right font-medium">
            Reviews
          </th>
        </tr>
      </thead>
      <tbody>
        {people.map((p) => (
          <tr key={p.identity} className="border-t border-stone-900/5">
            <td className="py-1.5">
              <span className="flex items-center gap-2">
                {p.avatar_url ? (
                  <img src={p.avatar_url} alt="" className="h-5 w-5 rounded-full" />
                ) : (
                  <span className="h-5 w-5 rounded-full bg-stone-300" aria-hidden="true" />
                )}
                {p.email_only ? (
                  <span title="Commits under an email not linked to a GitHub account">
                    {p.login} <span className="text-xs text-stone-400">(unlinked email)</span>
                  </span>
                ) : (
                  <a
                    href={`https://github.com/${p.login}`}
                    target="_blank"
                    rel="noreferrer"
                    className="hover:underline"
                  >
                    {p.login}
                  </a>
                )}
              </span>
            </td>
            <td className="py-1.5 text-right tabular-nums">{p.commits}</td>
            <td className="py-1.5 text-right tabular-nums">{p.prs_opened}</td>
            <td className="py-1.5 text-right tabular-nums">{p.prs_merged}</td>
            <td className="py-1.5 text-right tabular-nums">{p.reviews}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Num({ value, pending }: { value: number; pending: boolean }) {
  return (
    <td className="px-3 py-2.5 text-right tabular-nums">
      {pending ? <span className="text-stone-300">–</span> : value}
    </td>
  )
}

const IMPORT_EXAMPLE = `SP-29 GitHub Analyzer, https://github.com/RepoMetry/github-analyzer
SP-14 Chess AI, https://github.com/some-team/chess-ai
another-team/their-repo`

const STATUS_TEXT: Record<ImportLine['status'], string> = {
  added: 'Added',
  already_in_class: 'Already here',
  invalid: 'Skipped',
  not_found: 'Not found',
  private: 'Private',
  error: 'Error',
}

function ImportBox({ courseId, first }: { courseId: number; first: boolean }) {
  const importer = useImportToCourse()
  const [text, setText] = useState('')
  const [results, setResults] = useState<ImportLine[] | null>(null)

  async function readFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (file) setText(await file.text())
    event.target.value = ''
  }

  async function run() {
    const report = await importer.mutateAsync({ id: courseId, text })
    setResults(report.results)
    if (report.results.every((r) => r.status === 'added' || r.status === 'already_in_class'))
      setText('')
  }

  return (
    <section aria-label="Add projects" className="glass space-y-3 p-5">
      <div>
        <h3 className="text-lg font-semibold tracking-tight">
          {first ? 'Add your students’ projects' : 'Add more projects'}
        </h3>
        <p className="text-sm text-stone-600">
          Paste GitHub repository links or <code>owner/name</code>, one per line. Anything else on
          the line — a team number or project name — becomes the team label. You can also load a CSV
          or text file. Public repositories only.
        </p>
      </div>
      <label htmlFor="import-text" className="sr-only">
        Repositories to add
      </label>
      <textarea
        id="import-text"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={first ? 8 : 4}
        placeholder={IMPORT_EXAMPLE}
        className="w-full rounded-xl border border-stone-900/10 bg-white/70 px-3 py-2 font-mono text-sm"
      />
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={run}
          disabled={importer.isPending || !text.trim()}
          className="rounded-xl bg-gradient-to-br from-violet-500 to-violet-700 px-4 py-2 text-sm font-medium text-[#fff] shadow-md disabled:opacity-50"
        >
          {importer.isPending ? 'Checking each repository…' : 'Add to class'}
        </button>
        <label className="cursor-pointer rounded-xl bg-white/80 px-3 py-2 text-sm shadow-sm hover:bg-white">
          Load file…
          <input
            type="file"
            accept=".csv,.txt,text/plain,text/csv"
            onChange={readFile}
            className="sr-only"
          />
        </label>
      </div>
      {importer.isError && (
        <p role="alert" className="text-sm text-red-800">
          {importer.error.message}
        </p>
      )}
      {results && (
        <div role="status" className="space-y-1 text-sm">
          <p className="font-medium">
            {results.filter((r) => r.status === 'added').length} added
            {results.some((r) => r.status === 'added') &&
              ' — they sync one after another, so the table fills in over the next few minutes.'}
          </p>
          <ul className="space-y-0.5">
            {results.map((r) => (
              <li key={r.line} className="flex gap-2">
                <span
                  className={`w-24 shrink-0 ${
                    r.status === 'added'
                      ? 'text-emerald-700'
                      : r.status === 'already_in_class'
                        ? 'text-stone-500'
                        : 'text-red-700'
                  }`}
                >
                  {STATUS_TEXT[r.status]}
                </span>
                <span className="min-w-0">
                  <span className="text-stone-500">line {r.line}:</span>{' '}
                  {r.owner && r.name ? `${r.owner}/${r.name}` : r.input}
                  {r.label && <span className="text-stone-500"> ({r.label})</span>}
                  {r.message && r.status !== 'added' && (
                    <span className="block text-xs text-stone-500">{r.message}</span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

function ago(iso: string | null): string {
  if (!iso) return ''
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.round(hours / 24)}d ago`
}

function downloadCsv(hub: CourseHub) {
  const blob = new Blob([classCsv(hub)], { type: 'text/csv' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${hub.course.name.replace(/[^\w.-]+/g, '-')}-${hub.since.slice(0, 10)}-to-${hub.until.slice(0, 10)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

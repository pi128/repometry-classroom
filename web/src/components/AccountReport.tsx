import { useMutation, useQuery } from '@tanstack/react-query'
import { type FormEvent, Fragment, useState } from 'react'

import {
  type AccountReport as Report,
  type AccountRow,
  accountsCsv,
  download,
  fetchAccountReport,
  isReady,
  reposCsv,
  startAccountReport,
} from '../lib/accounts'
import { stagger } from '../lib/motion'
import { navigate, useSearchParam } from '../lib/navigation'

const DEPTHS = [10, 20, 50, 100] as const

/**
 * Account reports: upload a CSV of GitHub accounts (or paste the list), get one row
 * per account with its public repositories, contributors per repository, most active
 * contributors, languages, and weekly commits for the last year.
 *
 * The report runs on the API with the signed-in user's GitHub token and is polled
 * here until it finishes. Its id is kept in the address so a reload finds it again.
 */
export default function AccountReport() {
  const reportId = useSearchParam('report')
  return (
    <div className="space-y-6">
      <div className="enter flex flex-wrap items-end justify-between gap-3" style={stagger(1)}>
        <div>
          <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">Account report</h2>
          <p className="mt-1 text-sm text-stone-600">
            A list of GitHub accounts in, one row of figures per account out.
          </p>
        </div>
        {reportId && (
          <a href="/?view=accounts" className="btn-glass px-4 py-2 text-sm">
            New report
          </a>
        )}
      </div>
      {reportId ? <ReportView id={reportId} /> : <StartForm />}
    </div>
  )
}

function StartForm() {
  const [text, setText] = useState('')
  const [fileName, setFileName] = useState<string | null>(null)
  const [depth, setDepth] = useState<number>(20)
  const start = useMutation({
    mutationFn: () => startAccountReport(text, depth),
    onSuccess: (report) => navigate(`/?view=accounts&report=${encodeURIComponent(report.id)}`),
  })

  const lines = text.split(/\r?\n/).filter((l) => l.trim()).length

  const onFile = async (file: File | undefined) => {
    if (!file) return
    setFileName(file.name)
    setText(await readText(file))
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (text.trim()) start.mutate()
  }

  return (
    <form onSubmit={submit} className="glass enter space-y-5 p-6" style={stagger(2)}>
      <div>
        <label
          htmlFor="accounts-file"
          className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase"
        >
          Upload a CSV
        </label>
        <p className="mt-1 text-sm text-stone-600">
          One account or repository per line: <code>https://github.com/pallets</code>,{' '}
          <code>pallets</code>, or <code>pallets/flask</code>. Extra columns are fine.
        </p>
        <input
          id="accounts-file"
          type="file"
          accept=".csv,.txt,text/csv,text/plain"
          onChange={(e) => void onFile(e.target.files?.[0])}
          className="mt-3 block text-sm file:mr-3 file:rounded-full file:border-0 file:bg-violet-600 file:px-4 file:py-2 file:text-sm file:text-[#fff]"
        />
      </div>

      <div>
        <label
          htmlFor="accounts-text"
          className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase"
        >
          {fileName ? `Contents of ${fileName}` : 'Or paste the list'}
        </label>
        <textarea
          id="accounts-text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={8}
          placeholder={'https://github.com/pallets\nhttps://github.com/encode\ntiangolo'}
          className="mt-2 w-full rounded-2xl border border-white/70 bg-white/55 px-4 py-3 font-mono text-sm placeholder:text-stone-500 focus:border-violet-400 focus:bg-white/80 focus:outline-none"
        />
      </div>

      <fieldset>
        <legend className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
          Repositories to read per account
        </legend>
        <p className="mt-1 text-sm text-stone-600">
          Repository counts and languages cover every public repository. Contributors and activity
          are read for this many of the most recently pushed ones (forks skipped), which is what
          costs GitHub requests.
        </p>
        <div className="mt-2 flex gap-1" role="radiogroup">
          {DEPTHS.map((d) => (
            <label key={d} className="cursor-pointer">
              <input
                type="radio"
                name="depth"
                value={d}
                checked={depth === d}
                onChange={() => setDepth(d)}
                className="peer sr-only"
              />
              <span className="btn-glass inline-block px-4 py-1.5 text-sm peer-checked:bg-violet-600 peer-checked:text-[#fff]">
                {d}
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={start.isPending || !text.trim()}
          className="btn-accent px-5 py-2.5 text-sm"
        >
          {start.isPending
            ? 'Starting…'
            : `Analyse ${lines || ''} ${lines === 1 ? 'line' : 'lines'}`}
        </button>
        <span className="text-xs text-stone-500">Takes about a minute for 25 accounts.</span>
      </div>

      {start.isError && (
        <p role="alert" className="text-sm text-red-700">
          {start.error.message}
        </p>
      )}
    </form>
  )
}

/** A file's text. FileReader rather than `File.text()`, which older browsers lack. */
function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(reader.error ?? new Error('Could not read the file'))
    reader.readAsText(file)
  })
}

function ReportView({ id }: { id: string }) {
  const { data, isError, error } = useQuery({
    queryKey: ['account-report', id],
    queryFn: ({ signal }) => fetchAccountReport(id, signal),
    refetchInterval: (query) => (query.state.data?.status === 'running' ? 1500 : false),
    retry: false,
  })

  if (isError) {
    return (
      <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
        {error.message.includes('404')
          ? 'This report is no longer available (reports are kept until the server restarts). Start a new one.'
          : error.message}
      </p>
    )
  }
  if (!data) return <p className="text-sm text-stone-600">Loading the report…</p>

  return (
    <div className="space-y-6">
      <Progress report={data} />
      <Totals report={data} />
      <AccountsTable report={data} />
      {data.rejected.length > 0 && (
        <details className="glass px-5 py-3 text-sm">
          <summary className="cursor-pointer text-stone-700">
            {data.rejected.length} line{data.rejected.length === 1 ? '' : 's'} skipped
          </summary>
          <ul className="mt-2 space-y-1 text-stone-600">
            {data.rejected.map((r) => (
              <li key={r.line}>
                Line {r.line}: <code>{r.text}</code> ({r.reason})
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function Progress({ report }: { report: Report }) {
  const pct = report.total ? (report.done / report.total) * 100 : 0
  return (
    <section className="glass enter flex flex-wrap items-center gap-4 px-5 py-4" style={stagger(2)}>
      <div className="min-w-48 flex-1">
        <p role="status" className="text-sm text-stone-700">
          {report.status === 'running' &&
            `Reading GitHub: ${report.done} of ${report.total} accounts done`}
          {report.status === 'done' &&
            `${report.total} accounts · up to ${report.max_repos} repositories read per account`}
          {report.status === 'failed' && (
            <span className="text-red-700">{report.error ?? 'The report stopped.'}</span>
          )}
        </p>
        {report.status === 'running' && (
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-stone-900/5">
            <div className="h-full bg-violet-500 transition-all" style={{ width: `${pct}%` }} />
          </div>
        )}
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={report.done === 0}
          onClick={() => download('accounts.csv', accountsCsv(report))}
          className="btn-glass px-4 py-2 text-sm"
        >
          Export accounts CSV
        </button>
        <button
          type="button"
          disabled={report.done === 0}
          onClick={() => download('account-repositories.csv', reposCsv(report))}
          className="btn-glass px-4 py-2 text-sm"
        >
          Export repositories CSV
        </button>
      </div>
    </section>
  )
}

function Totals({ report }: { report: Report }) {
  const ready = report.accounts.filter(isReady)
  if (ready.length === 0) return null
  const sum = (f: (a: Required<AccountRow>) => number) => ready.reduce((s, a) => s + f(a), 0)
  const people = new Map<string, number>()
  for (const a of ready) {
    for (const c of a.top_contributors)
      people.set(c.login, (people.get(c.login) ?? 0) + c.contributions)
  }
  const top = [...people.entries()].sort((x, y) => y[1] - x[1])[0]
  const tiles = [
    { label: 'Accounts', value: ready.length.toLocaleString() },
    { label: 'Public repositories', value: sum((a) => a.public_repos).toLocaleString() },
    { label: 'Repositories read', value: sum((a) => a.analysed_repos).toLocaleString() },
    {
      label: 'With 2+ contributors',
      value: sum((a) => a.multi_contributor_repos).toLocaleString(),
    },
    { label: 'Most active contributor', value: top ? top[0] : 'none' },
  ]
  return (
    <section aria-label="Totals" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {tiles.map((t, i) => (
        <div key={t.label} className="glass enter px-4 py-3" style={stagger(i + 2)}>
          <p className="text-xs text-stone-500">{t.label}</p>
          <p className="mt-1 truncate text-xl font-semibold tabular-nums">{t.value}</p>
        </div>
      ))}
    </section>
  )
}

function AccountsTable({ report }: { report: Report }) {
  const [open, setOpen] = useState<string | null>(null)
  const head = 'px-3 py-2 text-left text-xs font-semibold text-stone-500'
  const num = 'px-3 py-2.5 text-right tabular-nums'
  return (
    <section className="glass enter overflow-x-auto p-2" style={stagger(3)}>
      <table className="w-full min-w-[900px] text-sm">
        <thead>
          <tr>
            <th className={head}>Account</th>
            <th className={`${head} text-right`}>Public repos</th>
            <th className={`${head} text-right`}>Read</th>
            <th
              className={`${head} text-right`}
              title="Repositories read that have two or more human contributors"
            >
              2+ contributors
            </th>
            <th className={`${head} text-right`} title="Median contributors per repository read">
              Median contributors
            </th>
            <th
              className={`${head} text-right`}
              title="Commits by the top 100 contributors of each repository read"
            >
              Contributions
            </th>
            <th
              className={`${head} text-right`}
              title="Public contributions on the profile's calendar, last 12 months (people only)"
            >
              Last year (profile)
            </th>
            <th className={head}>Top language</th>
            <th className={head}>Commits, 52 weeks</th>
          </tr>
        </thead>
        <tbody>
          {report.accounts.map((a) => (
            <Fragment key={a.target}>
              <tr className="border-t border-stone-900/5">
                <td className="px-3 py-2.5">
                  <button
                    type="button"
                    aria-expanded={open === a.target}
                    disabled={!isReady(a)}
                    onClick={() => setOpen(open === a.target ? null : a.target)}
                    className="flex items-center gap-2 text-left font-medium disabled:cursor-default"
                  >
                    {a.avatar_url ? (
                      <img src={a.avatar_url} alt="" className="h-6 w-6 rounded-full" />
                    ) : (
                      <span className="h-6 w-6 rounded-full bg-stone-900/10" />
                    )}
                    <span>
                      {a.target}
                      {a.kind && (
                        <span className="ml-1.5 text-xs font-normal text-stone-500">
                          {a.kind === 'Organization' ? 'org' : 'user'}
                        </span>
                      )}
                    </span>
                  </button>
                </td>
                {a.pending ? (
                  <td colSpan={8} className="px-3 py-2.5 text-stone-500">
                    Reading…
                  </td>
                ) : a.error ? (
                  <td colSpan={8} className="px-3 py-2.5 text-red-700">
                    {a.error}
                  </td>
                ) : (
                  <>
                    <td className={num}>{a.public_repos?.toLocaleString()}</td>
                    <td className={num}>{a.analysed_repos}</td>
                    <td className={num}>{a.multi_contributor_repos}</td>
                    <td className={num}>{a.median_contributors ?? '–'}</td>
                    <td className={num}>{a.total_contributions?.toLocaleString()}</td>
                    <td className={num}>{a.calendar_contributions?.toLocaleString() ?? '–'}</td>
                    <td className="px-3 py-2.5">{a.languages?.[0]?.language ?? '–'}</td>
                    <td className="px-3 py-2.5">
                      <Sparkline weeks={a.weekly_commits ?? null} />
                    </td>
                  </>
                )}
              </tr>
              {open === a.target && isReady(a) && (
                <tr>
                  <td colSpan={9} className="px-3 pb-4">
                    <AccountDetail account={a} />
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function AccountDetail({ account: a }: { account: Required<AccountRow> }) {
  const totalLang = a.languages.reduce((s, l) => s + l.repos, 0)
  return (
    <div className="grid gap-6 rounded-2xl bg-white/40 p-4 lg:grid-cols-[1fr_1fr_2fr]">
      <div>
        <h3 className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
          Languages
        </h3>
        <p className="text-xs text-stone-500">
          Main language of {totalLang} of {a.listed_repos - a.forks} own repositories
          {a.list_truncated ? ' (first 1,000 listed)' : ''}
        </p>
        <ul className="mt-2 space-y-1">
          {a.languages.slice(0, 8).map((l) => (
            <li key={l.language} className="flex justify-between gap-2">
              <span>{l.language}</span>
              <span className="text-stone-600 tabular-nums">
                {l.repos} ({((l.repos / Math.max(1, totalLang)) * 100).toFixed(0)}%)
              </span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3 className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
          Most active contributors
        </h3>
        <p className="text-xs text-stone-500">Commits across the repositories read</p>
        <ol className="mt-2 space-y-1">
          {a.top_contributors.slice(0, 10).map((c) => (
            <li key={c.login} className="flex justify-between gap-2">
              <a
                href={`https://github.com/${c.login}`}
                target="_blank"
                rel="noreferrer"
                className="truncate hover:underline"
              >
                {c.login}
              </a>
              <span className="shrink-0 text-stone-600 tabular-nums">
                {c.contributions.toLocaleString()} · {c.repos} repo{c.repos === 1 ? '' : 's'}
              </span>
            </li>
          ))}
        </ol>
      </div>
      <div className="overflow-x-auto">
        <h3 className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
          Contributors per repository
        </h3>
        <p className="text-xs text-stone-500">
          From GitHub&rsquo;s /contributors API, bots left out (hover a count for GitHub&rsquo;s own
          figure)
        </p>
        <table className="mt-2 w-full text-sm">
          <thead>
            <tr className="text-xs text-stone-500">
              <th className="py-1 text-left font-medium">Repository</th>
              <th className="py-1 text-left font-medium">Language</th>
              <th className="py-1 pl-3 text-right font-medium">Contributors</th>
              <th className="py-1 pl-3 text-right font-medium">Commits</th>
              <th className="py-1 pl-3 text-right font-medium">Last push</th>
            </tr>
          </thead>
          <tbody>
            {a.repos.map((r) => (
              <tr key={r.full_name} className="border-t border-stone-900/5">
                <td className="py-1">
                  <a href={r.html_url} target="_blank" rel="noreferrer" className="hover:underline">
                    {r.name}
                  </a>
                  {r.archived && <span className="ml-1 text-xs text-stone-500">archived</span>}
                </td>
                <td className="py-1 text-stone-600">{r.language ?? '–'}</td>
                <td
                  className="py-1 pl-3 text-right tabular-nums"
                  title={
                    r.note ??
                    `GitHub's /contributors endpoint lists ${r.contributors_github ?? '?'}, bots included`
                  }
                >
                  {r.contributors ?? '?'}
                </td>
                <td className="py-1 pl-3 text-right tabular-nums">
                  {r.contributions.toLocaleString()}
                </td>
                <td className="py-1 pl-3 text-right text-stone-600 tabular-nums">
                  {r.pushed_at ? r.pushed_at.slice(0, 10) : '–'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** 52 weekly commit counts as a small line; the total sits beside it. */
function Sparkline({ weeks }: { weeks: number[] | null }) {
  if (!weeks) return <span className="text-stone-500">–</span>
  const max = Math.max(1, ...weeks)
  const w = 104
  const h = 22
  const points = weeks
    .map((n, i) => `${((i / (weeks.length - 1)) * w).toFixed(1)},${(h - (n / max) * h).toFixed(1)}`)
    .join(' ')
  const total = weeks.reduce((s, n) => s + n, 0)
  return (
    <span className="flex items-center gap-2">
      <svg
        width={w}
        height={h}
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label={`${total} commits in the last 52 weeks`}
      >
        <polyline
          points={points}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          className="text-violet-500"
        />
      </svg>
      <span className="text-xs text-stone-600 tabular-nums">{total.toLocaleString()}</span>
    </span>
  )
}

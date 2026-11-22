import { useQuery } from '@tanstack/react-query'

import AddRepository from './components/AddRepository'
import AuthNotice from './components/AuthNotice'
import RepositoryList from './components/RepositoryList'
import RepositoryView from './components/RepositoryView'
import SignInPanel from './components/SignInPanel'
import UserBadge from './components/UserBadge'
import { useMe } from './hooks/useMe'
import { fetchHealth } from './lib/api'

/**
 * Phase 4 shell.
 *
 * Signed out, it offers sign-in. Signed in, it lists repositories, says when each
 * was last read, and lets one be synced now. A repository's page (summary, languages,
 * metrics, contributors) opens from `?repo=<id>`. Every figure shown comes from the API; there is no sample chart,
 * because a fake number that looks real in a demo is worse than an empty screen.
 */
export default function App() {
  const { data: me, isPending, isError, error } = useMe()
  const repoParam = new URLSearchParams(window.location.search).get('repo')
  const metricsFor = repoParam !== null && /^\d+$/.test(repoParam) ? Number(repoParam) : null

  return (
    <div className="min-h-screen text-stone-900">
      <header className="sticky top-0 z-10 px-4 pt-4 sm:px-6">
        <div className="glass mx-auto flex max-w-6xl items-center justify-between rounded-full py-2 pr-2 pl-5">
          <a href="/" className="flex items-center gap-2.5">
            <Mark />
            <h1 className="text-base font-semibold tracking-tight">RepoMetry</h1>
          </a>
          {me ? <UserBadge me={me} /> : <span className="py-4" />}
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        <AuthNotice />

        {isPending && (
          <p role="status" className="text-stone-600">
            Checking your session…
          </p>
        )}

        {isError && (
          <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
            Cannot reach the API: {error.message}. Is it running on port 8000?
          </p>
        )}

        {!isPending && !isError && !me && <SignInPanel />}

        {me && metricsFor !== null && <RepositoryView repositoryId={metricsFor} />}

        {me && metricsFor === null && (
          <div className="space-y-6">
            <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">
              {`${greeting()}, ${me.login}`}
            </h2>
            <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
              <RepositoryList />
              <div className="space-y-6">
                <AddRepository />
                <p className="px-2 text-xs leading-relaxed text-stone-600">
                  Syncing reads pull requests, reviews, issues, and commits into this
                  application&rsquo;s own database. Open a repository&rsquo;s metrics to see what
                  they say.
                </p>
              </div>
            </div>
          </div>
        )}
      </main>

      <StackStatus />
    </div>
  )
}

function greeting(now = new Date()): string {
  const hour = now.getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

/** Three rising bars: the product is about trends. Decorative only. */
function Mark() {
  return (
    <span
      aria-hidden="true"
      className="flex h-8 w-8 items-end justify-center gap-[3px] rounded-full bg-stone-900 pb-2"
    >
      <span className="h-2 w-[3px] rounded-full bg-amber-200" />
      <span className="h-3 w-[3px] rounded-full bg-amber-300" />
      <span className="h-4 w-[3px] rounded-full bg-amber-400" />
    </span>
  )
}

/** A quiet footer so a broken backend is visible without opening a terminal. */
function StackStatus() {
  const { data, isError } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    retry: false,
  })
  const healthy = data?.status === 'ok' && data.database === 'ok'

  return (
    <footer className="mx-auto max-w-6xl px-4 pb-10 text-xs text-stone-600 sm:px-6">
      <span className="glass inline-flex items-center gap-2 rounded-full px-3 py-1.5">
        <span
          aria-hidden="true"
          className={`h-1.5 w-1.5 rounded-full ${healthy ? 'bg-emerald-500' : isError ? 'bg-red-500' : 'bg-stone-400'}`}
        />
        {isError && <span role="status">API unreachable</span>}
        {data && (
          <span role="status">
            API {data.status} · database {data.database}
          </span>
        )}
      </span>
    </footer>
  )
}

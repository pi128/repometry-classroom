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
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-6 py-4">
          <h1 className="text-lg font-semibold tracking-tight">SP-29 GitHub Analyzer</h1>
          {me ? <UserBadge me={me} /> : null}
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-10">
        <AuthNotice />

        {isPending && (
          <p role="status" className="text-slate-600">
            Checking your session…
          </p>
        )}

        {isError && (
          <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
            Cannot reach the API: {error.message}. Is it running on port 8000?
          </p>
        )}

        {!isPending && !isError && !me && <SignInPanel />}

        {me && metricsFor !== null && <RepositoryView repositoryId={metricsFor} />}

        {me && metricsFor === null && (
          <div className="space-y-6">
            <RepositoryList />
            <AddRepository />
            <p className="text-xs text-slate-500">
              Syncing reads pull requests, reviews, issues, and commits into this
              application&rsquo;s own database. Open a repository&rsquo;s metrics to see what they
              say.
            </p>
          </div>
        )}
      </main>

      <StackStatus />
    </div>
  )
}

/** A quiet footer so a broken backend is visible without opening a terminal. */
function StackStatus() {
  const { data, isError } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    retry: false,
  })

  return (
    <footer className="mx-auto max-w-3xl px-6 pb-10 text-xs text-slate-500">
      {isError && <span role="status">API unreachable</span>}
      {data && (
        <span role="status">
          API {data.status} · database {data.database}
        </span>
      )}
    </footer>
  )
}

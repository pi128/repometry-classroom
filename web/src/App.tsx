import { useQuery } from '@tanstack/react-query'

import AddRepository from './components/AddRepository'
import AuthNotice from './components/AuthNotice'
import RepositoryList from './components/RepositoryList'
import SignInPanel from './components/SignInPanel'
import UserBadge from './components/UserBadge'
import { useMe } from './hooks/useMe'
import { fetchHealth } from './lib/api'

/**
 * Phase 2 shell.
 *
 * Signed out, it offers sign-in. Signed in, it lists repositories, says when each
 * was last read, and lets one be synced now. There is still no dashboard and no
 * sample chart: a fake number that looks real in a demo is worse than an empty
 * screen, and worse again in a report.
 */
export default function App() {
  const { data: me, isPending, isError, error } = useMe()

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

        {me && (
          <div className="space-y-6">
            <RepositoryList />
            <AddRepository />
            <p className="text-xs text-slate-500">
              Syncing reads pull requests, reviews, issues, and commits into this
              application&rsquo;s own database. The metrics dashboard is not built yet, so there is
              nothing to look at beyond the sync results.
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

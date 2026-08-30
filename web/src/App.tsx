import { useQuery } from '@tanstack/react-query'

import AuthNotice from './components/AuthNotice'
import SignInPanel from './components/SignInPanel'
import UserBadge from './components/UserBadge'
import { useMe } from './hooks/useMe'
import { fetchHealth } from './lib/api'

/**
 * Phase 1 shell.
 *
 * Signed out, it offers sign-in. Signed in, it says so and states plainly what
 * does not exist yet. There is no placeholder dashboard and no sample chart: a
 * fake number that looks real in a demo is worse than an empty screen, and worse
 * again in a report.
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
          <section className="rounded-lg border border-slate-200 bg-white p-6">
            <h2 className="text-base font-semibold">You are signed in as {me.login}</h2>
            <p className="mt-2 text-sm text-slate-600">
              Repository sync and the metrics dashboard are not built yet. Nothing has been read
              from your repositories.
            </p>
            <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-slate-500">Granted scopes</dt>
              <dd className="font-mono">{me.scopes || 'none'}</dd>
            </dl>
          </section>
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

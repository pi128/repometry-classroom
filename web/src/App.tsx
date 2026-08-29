import { useQuery } from '@tanstack/react-query'

import { fetchHealth } from './lib/api'

/**
 * Phase 0 shell.
 *
 * Its only job is to prove the browser can reach the API and the API can reach
 * Postgres, and to establish the three states every panel in this application
 * will need: loading, error, and loaded. There is no placeholder metric data
 * here on purpose -- a fake number that looks real in a demo is worse than an
 * empty screen.
 */
export default function App() {
  const { data, isPending, isError, error } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
  })

  return (
    <main className="min-h-screen bg-slate-50 p-8 text-slate-900">
      <div className="mx-auto max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">SP-29 GitHub Analyzer</h1>
        <p className="mt-1 text-sm text-slate-600">
          Read-only delivery metrics for a GitHub repository.
        </p>

        <section
          aria-labelledby="stack-status"
          className="mt-8 rounded-lg border border-slate-200 bg-white p-5"
        >
          <h2 id="stack-status" className="text-sm font-medium text-slate-500 uppercase">
            Stack status
          </h2>

          {isPending && (
            <p className="mt-2 text-slate-600" role="status">
              Checking the API&hellip;
            </p>
          )}

          {isError && (
            <p className="mt-2 text-red-700" role="alert">
              Cannot reach the API: {error.message}. Is it running on port 8000?
            </p>
          )}

          {data && (
            <dl className="mt-2 grid grid-cols-2 gap-2 text-sm">
              <dt className="text-slate-500">API</dt>
              <dd className="font-medium">{data.status}</dd>
              <dt className="text-slate-500">Database</dt>
              <dd className="font-medium">{data.database}</dd>
            </dl>
          )}
        </section>
      </div>
    </main>
  )
}

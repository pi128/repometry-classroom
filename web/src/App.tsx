import { useQuery } from '@tanstack/react-query'

import AccountReport from './components/AccountReport'
import AddRepository from './components/AddRepository'
import AuthNotice from './components/AuthNotice'
import HubOverview from './components/HubOverview'
import RepositoryList from './components/RepositoryList'
import RepositoryView from './components/RepositoryView'
import SignInPanel from './components/SignInPanel'
import UserBadge from './components/UserBadge'
import { useMe } from './hooks/useMe'
import { fetchHealth } from './lib/api'
import { COURSE, TEAM } from './lib/credits'
import ThemeProvider from './components/ThemeProvider'
import { stagger } from './lib/motion'
import { useInAppLinks, useRepoParam, useSearchParam } from './lib/navigation'
import { useTheme } from './lib/theme'

/**
 * Phase 4 shell.
 *
 * Signed out, it offers sign-in. Signed in, it lists repositories, says when each
 * was last read, and lets one be synced now. A repository's page (summary, languages,
 * metrics, contributors) opens from `?repo=<id>`. Every figure shown comes from the API; there is no sample chart,
 * because a fake number that looks real in a demo is worse than an empty screen.
 */
export default function App() {
  return (
    <ThemeProvider>
      <Shell />
    </ThemeProvider>
  )
}

function Shell() {
  const { data: me, isPending, isError, error } = useMe()
  const metricsFor = useRepoParam()
  const accountsOpen = useSearchParam('view') === 'accounts' && metricsFor === null
  useInAppLinks()

  return (
    <div className="mx-auto flex min-h-screen max-w-[1440px] gap-6 p-4 text-stone-900 sm:p-6">
      <Sidebar
        signedIn={Boolean(me) || isPending}
        repoOpen={metricsFor !== null}
        accountsOpen={accountsOpen}
      />

      <div className="min-w-0 flex-1">
        <div className="page-fade sticky top-0 z-10 -mx-2 -mt-4 px-2 pt-4 pb-3 sm:-mt-6 sm:pt-6">
          <header className="glass enter flex items-center justify-between rounded-full py-2 pr-2 pl-5">
            <a href="/" className={`flex items-center gap-2.5 ${me ? 'lg:hidden' : ''}`}>
              <Mark />
              <span className="text-base font-semibold tracking-tight">RepoMetry</span>
            </a>
            <p className={me ? 'hidden text-sm text-stone-500 lg:block' : 'hidden'}>
              {metricsFor !== null
                ? 'Repositories / Dashboard'
                : accountsOpen
                  ? 'Account report'
                  : 'Repositories'}
            </p>
            <div className="flex items-center gap-3">
              <ThemeSwitch />
              {me ? <UserBadge me={me} /> : <span className="py-4" />}
            </div>
          </header>
        </div>

        <main
          key={metricsFor ?? (accountsOpen ? 'accounts' : 'list')}
          className="enter py-8"
          style={{ animationDuration: '500ms' }}
        >
          <AuthNotice />

          {isPending && (
            <p role="status" className="sr-only">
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

          {me && accountsOpen && <AccountReport />}

          {me && metricsFor === null && !accountsOpen && (
            <div className="space-y-6">
              <h2
                className="enter text-3xl font-semibold tracking-tight sm:text-4xl"
                style={stagger(1)}
              >
                {`${greeting()}, ${me.login}`}
              </h2>
              <HubOverview />
              <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
                <RepositoryList />
                <div className="space-y-6">
                  <AddRepository />
                  <a href="/?view=accounts" className="glass enter block p-6" style={stagger(6)}>
                    <h2 className="text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
                      Analyse a list of accounts
                    </h2>
                    <p className="mt-1 text-sm text-stone-600">
                      Upload a CSV of GitHub accounts for repository counts, contributors per
                      repository, most active contributors, languages, and activity.
                    </p>
                    <span className="mt-3 inline-block text-sm font-medium text-violet-700">
                      Open account report →
                    </span>
                  </a>
                  <p className="px-2 text-xs leading-relaxed text-stone-600">
                    Repositories sync on their own: right after you add one, then every hour.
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
    </div>
  )
}

/** Navigation that only names places that exist: the list, and the open repository's sections. */
function Sidebar({
  signedIn,
  repoOpen,
  accountsOpen,
}: {
  signedIn: boolean
  repoOpen: boolean
  accountsOpen: boolean
}) {
  // Signed out there is nowhere to go yet; an empty rail beside the sign-in card only adds noise.
  if (!signedIn) return null
  const item = (active: boolean) =>
    `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors ${
      active
        ? 'bg-white/85 font-semibold text-stone-900 shadow-sm'
        : 'text-stone-600 hover:bg-white/50'
    }`
  return (
    <aside className="glass enter sticky top-6 hidden h-[calc(100vh-3rem)] w-60 shrink-0 flex-col p-4 lg:flex">
      <a href="/" className="flex items-center gap-3 rounded-2xl px-2 py-2">
        <Mark />
        <span>
          <h1 className="text-base leading-tight font-semibold tracking-tight">RepoMetry</h1>
          <span className="text-xs text-stone-500">Delivery analytics</span>
        </span>
      </a>
      <hr className="my-4 border-stone-900/5" />
      {
        <nav aria-label="Main" className="space-y-1">
          <p className="px-3 pb-1 text-[11px] font-semibold tracking-[0.14em] text-stone-400 uppercase">
            Main
          </p>
          <a href="/" className={item(!repoOpen && !accountsOpen)}>
            <Icon d="M4 5h16M4 12h16M4 19h10" /> Repositories
          </a>
          <a href="/?view=accounts" className={item(accountsOpen)}>
            <Icon d="M16 20v-1a4 4 0 00-4-4H6a4 4 0 00-4 4v1M9 11a4 4 0 100-8 4 4 0 000 8zM22 20v-1a4 4 0 00-3-3.9M16 3.1a4 4 0 010 7.8" />{' '}
            Account report
          </a>
          {repoOpen && (
            <>
              <p className="px-3 pt-4 pb-1 text-[11px] font-semibold tracking-[0.14em] text-stone-400 uppercase">
                Repository
              </p>
              <a href="#overview" className={item(true)}>
                <Icon d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z" /> Dashboard
              </a>
              <a href="#activity" className={item(false)}>
                <Icon d="M3 12h4l3-8 4 16 3-8h4" /> Activity
              </a>
              <a href="#team" className={item(false)}>
                <Icon d="M16 20v-1a4 4 0 00-4-4H6a4 4 0 00-4 4v1M9 11a4 4 0 100-8 4 4 0 000 8zM22 20v-1a4 4 0 00-3-3.9M16 3.1a4 4 0 010 7.8" />{' '}
                Team
              </a>
              <a href="#all-metrics" className={item(false)}>
                <Icon d="M4 20V10M10 20V4M16 20v-7M22 20H2" /> All metrics
              </a>
            </>
          )}
        </nav>
      }
      <p className="mt-auto px-3 text-xs leading-relaxed text-stone-500">
        Read-only: nothing is ever changed on GitHub.
      </p>
    </aside>
  )
}

/** Sun and moon, like a segmented control: the current theme is the raised half. */
function ThemeSwitch() {
  const { theme, setTheme } = useTheme()
  const half = (t: 'light' | 'dark', label: string, d: string) => (
    <button
      type="button"
      aria-label={label}
      aria-pressed={theme === t}
      onClick={() => setTheme(t)}
      className={`flex h-8 w-8 items-center justify-center rounded-full transition-colors ${
        theme === t ? 'bg-white/90 text-stone-900 shadow-sm' : 'text-stone-500 hover:text-stone-800'
      }`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        className="h-4 w-4"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d={d} />
      </svg>
    </button>
  )
  return (
    <div role="group" aria-label="Theme" className="flex gap-0.5 rounded-full bg-stone-900/5 p-0.5">
      {half(
        'light',
        'Light theme',
        'M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4M12 8a4 4 0 100 8 4 4 0 000-8z'
      )}
      {half('dark', 'Dark theme', 'M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z')}
    </div>
  )
}

function Icon({ d }: { d: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="h-4.5 w-4.5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={d} />
    </svg>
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
      className="flex h-9 w-9 items-end justify-center gap-[3px] logo-tile rounded-xl pb-2.5 shadow-md shadow-indigo-300/40"
    >
      <span className="h-2 w-[3px] rounded-full bg-[#fff]/60" />
      <span className="h-3 w-[3px] rounded-full bg-[#fff]/80" />
      <span className="h-4 w-[3px] rounded-full bg-[#fff]" />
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
    <footer className="flex flex-col gap-3 text-xs text-stone-600 sm:flex-row sm:items-center sm:justify-between">
      <span className="glass inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5">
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
      <p className="text-stone-500 sm:text-right">
        <span className="font-medium text-stone-700">SP-29 GitHub Analyzer</span> · {COURSE}
        <br />
        {TEAM.join(', ')}
      </p>
    </footer>
  )
}

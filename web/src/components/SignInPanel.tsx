import { signInUrl } from '../lib/api'

/**
 * The signed-out state.
 *
 * The link is an anchor, not a button with a click handler: sign-in is a
 * full-page navigation to github.com, so making it a real link means it opens in
 * a new tab, gets a status bar preview, and works before JavaScript settles.
 */
export default function SignInPanel() {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-8 text-center">
      <h2 className="text-lg font-semibold">Sign in to get started</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-slate-600">
        We ask GitHub for permission to read your profile — nothing else. This application never
        writes to GitHub: it creates no issues, leaves no comments, and merges nothing.
      </p>
      <a
        href={signInUrl()}
        className="mt-6 inline-flex items-center gap-2 rounded-md bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-500 focus-visible:ring-offset-2"
      >
        Sign in with GitHub
      </a>
    </section>
  )
}

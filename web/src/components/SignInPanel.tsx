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
    <section className="glass mx-auto max-w-2xl px-8 py-14 text-center sm:px-14">
      <p className="text-xs font-semibold tracking-[0.2em] text-stone-600 uppercase">
        Delivery metrics for any public repository
      </p>
      <h2 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">
        Sign in to get started
      </h2>
      <p className="mx-auto mt-4 max-w-md text-sm leading-relaxed text-stone-700">
        We ask GitHub for permission to read your profile and nothing else. This application never
        writes to GitHub: it creates no issues, leaves no comments, and merges nothing.
      </p>
      <a
        href={signInUrl()}
        className="btn-accent mt-8 px-6 py-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-700 focus-visible:ring-offset-2"
      >
        Sign in with GitHub
      </a>
    </section>
  )
}

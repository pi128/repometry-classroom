import { useEffect, useState } from 'react'

const MESSAGES: Record<string, string> = {
  denied: 'You cancelled the GitHub sign-in. Nothing was shared with us.',
  failed: 'GitHub could not complete the sign-in. Please try again.',
}

/**
 * Reports the outcome the callback redirected us with.
 *
 * The parameter is removed from the URL once read, so refreshing the page does
 * not resurrect a message about something that happened minutes ago.
 */
export default function AuthNotice() {
  const [message, setMessage] = useState<string | null>(null)

  useEffect(() => {
    const outcome = new URLSearchParams(window.location.search).get('auth')
    if (!outcome) return
    setMessage(MESSAGES[outcome] ?? 'Sign-in did not complete. Please try again.')
    window.history.replaceState({}, '', window.location.pathname)
  }, [])

  if (!message) return null

  return (
    <p role="status" className="mb-4 rounded-md bg-amber-50 px-4 py-3 text-sm text-amber-900">
      {message}
    </p>
  )
}

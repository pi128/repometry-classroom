import type { Me } from '../lib/api'
import { useSignOut } from '../hooks/useMe'
import Avatar from './Avatar'

export default function UserBadge({ me }: { me: Me }) {
  const signOut = useSignOut()

  return (
    <div className="flex items-center gap-2 sm:gap-3">
      <Avatar login={me.login} url={me.avatar_url} ring />
      <span className="text-sm text-stone-700">
        <span className="hidden sm:inline">Welcome, </span>
        <span className="font-medium text-stone-900">{me.login}</span>
      </span>
      <button
        type="button"
        onClick={() => signOut.mutate()}
        disabled={signOut.isPending}
        className="btn-glass px-4 py-1.5 text-sm"
      >
        {signOut.isPending ? 'Signing out…' : 'Sign out'}
      </button>
    </div>
  )
}

import type { Me } from '../lib/api'
import { useSignOut } from '../hooks/useMe'
import Avatar from './Avatar'

export default function UserBadge({ me }: { me: Me }) {
  const signOut = useSignOut()

  return (
    <div className="flex items-center gap-3">
      <Avatar login={me.login} url={me.avatar_url} />
      <span className="text-sm font-medium">{me.login}</span>
      <button
        type="button"
        onClick={() => signOut.mutate()}
        disabled={signOut.isPending}
        className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50"
      >
        {signOut.isPending ? 'Signing out…' : 'Sign out'}
      </button>
    </div>
  )
}

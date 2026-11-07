interface AvatarProps {
  login: string
  url: string | null
}

/**
 * Every value here comes from GitHub, so it is treated as untrusted input.
 *
 * React escapes the login for us. The avatar URL is checked to be https before
 * it reaches an `src`: an http URL would be mixed content on a deployed
 * instance, and a `data:` URL would let an arbitrarily large payload render as
 * an image. Anything else falls back to the initial.
 */
export default function Avatar({ login, url }: AvatarProps) {
  const safe = url?.startsWith('https://') ? url : null

  if (!safe) {
    return (
      <span
        aria-hidden="true"
        className="flex h-8 w-8 items-center justify-center rounded-full bg-stone-300 text-sm font-semibold text-stone-700"
      >
        {login.slice(0, 1).toUpperCase()}
      </span>
    )
  }

  return (
    <img
      src={safe}
      alt=""
      width={32}
      height={32}
      className="h-8 w-8 rounded-full bg-stone-200 ring-2 ring-white/70"
    />
  )
}

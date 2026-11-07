interface AvatarProps {
  login: string
  url: string | null
  /** The accent ring, for the signed-in user. It draws outside the box, so lists leave it off. */
  ring?: boolean
}

/**
 * Every value here comes from GitHub, so it is treated as untrusted input.
 *
 * React escapes the login for us. The avatar URL is checked to be https before
 * it reaches an `src`: an http URL would be mixed content on a deployed
 * instance, and a `data:` URL would let an arbitrarily large payload render as
 * an image. Anything else falls back to the initial.
 */
export default function Avatar({ login, url, ring = false }: AvatarProps) {
  const safe = url?.startsWith('https://') ? url : null

  if (!safe) {
    return (
      <span
        aria-hidden="true"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-violet-600 text-sm font-semibold text-[#fff]"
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
      className={`h-8 w-8 shrink-0 rounded-full bg-stone-200 ${
        ring
          ? 'ring-2 ring-violet-400 ring-offset-2 ring-offset-white/60'
          : 'border border-stone-900/10'
      }`}
    />
  )
}

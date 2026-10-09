import { type FormEvent, useState } from 'react'

import { useAddRepository, useSuggestions } from '../hooks/useRepositories'

/**
 * Two ways to pick a repository, because our scope decides what we can offer.
 *
 * `read:user` lets us list the signed-in user's own public repositories, which
 * needs no repository scope at all. Listing everything they can reach would need
 * `repo` — read *and write* across everything they see — so the owner/name field
 * covers the rest: any public repository on GitHub, owned by anyone.
 */
export default function AddRepository() {
  const [value, setValue] = useState('')
  const add = useAddRepository()
  const suggestions = useSuggestions(true)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const [owner, name] = value.trim().split('/')
    if (!owner || !name) return
    add.mutate({ owner, name }, { onSuccess: () => setValue('') })
  }

  const malformed = value.trim().length > 0 && value.trim().split('/').length !== 2

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5">
      <h2 className="text-base font-semibold">Add a repository</h2>
      <p className="mt-1 text-sm text-slate-600">
        Any public repository. We only ever read from it.
      </p>

      <form onSubmit={submit} className="mt-4 flex gap-2">
        <label htmlFor="repo" className="sr-only">
          Repository, as owner/name
        </label>
        <input
          id="repo"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder="pydantic/pydantic"
          aria-describedby={malformed ? 'repo-hint' : undefined}
          aria-invalid={malformed || undefined}
          className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={add.isPending || malformed || !value.trim()}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
        >
          {add.isPending ? 'Adding…' : 'Add'}
        </button>
      </form>

      {malformed && (
        <p id="repo-hint" className="mt-2 text-sm text-amber-800">
          Use the form owner/name, like pydantic/pydantic.
        </p>
      )}

      {add.isError && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {add.error.message}
        </p>
      )}

      {suggestions.data && suggestions.data.length > 0 && (
        <div className="mt-4">
          <h3 className="text-xs font-medium tracking-wide text-slate-500 uppercase">Yours</h3>
          <ul className="mt-2 flex flex-wrap gap-2">
            {suggestions.data.slice(0, 8).map((s) => (
              <li key={`${s.owner}/${s.name}`}>
                <button
                  type="button"
                  onClick={() => setValue(`${s.owner}/${s.name}`)}
                  className="rounded-full border border-slate-300 px-3 py-1 text-xs hover:bg-slate-100"
                >
                  {s.owner}/{s.name}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

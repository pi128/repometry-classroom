import { useRepositories } from '../hooks/useRepositories'
import RepositoryRow from './RepositoryRow'

export default function RepositoryList() {
  const { data, isPending, isError, error } = useRepositories()

  if (isPending) {
    return (
      <p role="status" className="text-slate-600">
        Loading your repositories…
      </p>
    )
  }

  if (isError) {
    return (
      <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
        {error.message}
      </p>
    )
  }

  if (data.length === 0) {
    return (
      <section className="rounded-lg border border-dashed border-slate-300 p-6 text-center">
        <p className="text-sm text-slate-600">
          No repositories yet. Add one below and sync it to pull in its history.
        </p>
      </section>
    )
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white px-5">
      <h2 className="sr-only">Your repositories</h2>
      <ul>
        {data.map((repository) => (
          <RepositoryRow key={repository.id} repository={repository} />
        ))}
      </ul>
    </section>
  )
}

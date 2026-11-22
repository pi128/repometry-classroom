import { useRepositories } from '../hooks/useRepositories'
import RepositoryRow from './RepositoryRow'

export default function RepositoryList() {
  const { data, isPending, isError, error } = useRepositories()

  if (isPending) {
    return (
      <p role="status" className="text-stone-600">
        Loading your repositories…
      </p>
    )
  }

  if (isError) {
    return (
      <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
        {error.message}
      </p>
    )
  }

  if (data.length === 0) {
    return (
      <section className="glass p-10 text-center">
        <p className="text-sm text-stone-700">
          No repositories yet. Add one below and sync it to pull in its history.
        </p>
      </section>
    )
  }

  return (
    <section className="glass p-2 sm:p-3">
      <h2 className="px-4 pt-3 pb-1 text-sm font-semibold text-stone-700">Your repositories</h2>
      <ul>
        {data.map((repository) => (
          <RepositoryRow key={repository.id} repository={repository} />
        ))}
      </ul>
    </section>
  )
}

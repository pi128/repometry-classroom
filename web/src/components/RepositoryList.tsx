import { useRepositories } from '../hooks/useRepositories'
import { stagger } from '../lib/motion'
import { RepositoryListSkeleton } from './Placeholders'
import RepositoryRow from './RepositoryRow'

export default function RepositoryList() {
  const { data, isPending, isError, error } = useRepositories()

  if (isPending) {
    return (
      <>
        <p role="status" className="sr-only">
          Loading your repositories…
        </p>
        <RepositoryListSkeleton />
      </>
    )
  }

  if (isError) {
    return (
      <p role="alert" className="glass px-5 py-3 text-sm text-red-800">
        {error.message}
      </p>
    )
  }

  if (!data || data.length === 0) {
    return (
      <section className="glass p-10 text-center">
        <p className="text-sm text-stone-700">
          No repositories yet. Add one below and sync it to pull in its history.
        </p>
      </section>
    )
  }

  return (
    <section className="glass enter p-2 sm:p-3" style={stagger(4)}>
      <h2 className="flex items-center gap-2 px-4 pt-3 pb-1 text-xs font-semibold tracking-[0.12em] text-stone-500 uppercase">
        Your repositories
        <span className="rounded-full bg-violet-600 px-2 py-0.5 text-[11px] tracking-normal text-[#fff]">
          {data.length}
        </span>
      </h2>
      <ul>
        {data.map((repository, i) => (
          <RepositoryRow key={repository.id} repository={repository} index={i} />
        ))}
      </ul>
    </section>
  )
}

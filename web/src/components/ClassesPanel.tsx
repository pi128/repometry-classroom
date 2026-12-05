import { useState, type FormEvent } from 'react'

import { useCourses, useCreateCourse } from '../hooks/useCourses'
import { navigate } from '../lib/navigation'

/**
 * Classes on the home page: each is a named list of student project
 * repositories, opened at `?class=<id>`. Creating one goes straight to it, where
 * the list of repositories is pasted in.
 */
export default function ClassesPanel() {
  const { data: courses, isError, error } = useCourses()
  const create = useCreateCourse()
  const [name, setName] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    const course = await create.mutateAsync(trimmed)
    setName('')
    navigate(`?class=${course.id}`)
  }

  return (
    <section aria-label="Classes" className="glass space-y-4 p-5">
      <div>
        <h2 className="text-lg font-semibold tracking-tight">Classes</h2>
        <p className="text-sm text-stone-600">
          Group student project repositories and see every team side by side.
        </p>
      </div>

      {isError && (
        <p role="alert" className="text-sm text-red-800">
          {error.message}
        </p>
      )}

      {courses && courses.length > 0 && (
        <ul className="space-y-1">
          {courses.map((course) => (
            <li key={course.id}>
              <a
                href={`?class=${course.id}`}
                className="flex items-center justify-between rounded-xl px-3 py-2 text-sm hover:bg-white/60"
              >
                <span className="font-medium text-stone-900">{course.name}</span>
                <span className="text-stone-500 tabular-nums">
                  {course.repositories} {course.repositories === 1 ? 'project' : 'projects'}
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={submit} className="flex gap-2">
        <label htmlFor="new-class" className="sr-only">
          New class name
        </label>
        <input
          id="new-class"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. CS 4850 Fall 2026"
          maxLength={200}
          className="min-w-0 flex-1 rounded-xl border border-stone-900/10 bg-white/70 px-3 py-2 text-sm"
        />
        <button
          type="submit"
          disabled={create.isPending || !name.trim()}
          className="rounded-xl bg-gradient-to-br from-violet-500 to-violet-700 px-4 py-2 text-sm font-medium text-[#fff] shadow-md disabled:opacity-50"
        >
          New class
        </button>
      </form>
      {create.isError && (
        <p role="alert" className="text-sm text-red-800">
          {create.error.message}
        </p>
      )}
    </section>
  )
}

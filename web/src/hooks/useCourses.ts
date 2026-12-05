import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  createCourse,
  deleteCourse,
  fetchCourseHub,
  fetchCourses,
  importToCourse,
  removeFromCourse,
  renameCourse,
} from '../lib/api'
import { permittedPreviousData, protectedData } from './protectedData'
import { refreshDashboard, refreshOptions } from './refresh'
import { FIRST_SYNC_POLL_MS } from './useRepositories'

export const COURSES_KEY = ['courses'] as const

export function useCourses() {
  return protectedData(
    useQuery({
      queryKey: COURSES_KEY,
      queryFn: ({ signal }) => fetchCourses(signal),
      retry: false,
    })
  )
}

/** A class's projects; polls quickly while any of them is still waiting for its first sync. */
export function useCourseHub(id: number, days: number) {
  return protectedData(
    useQuery({
      ...refreshOptions,
      queryKey: ['hub', 'course', id, days],
      queryFn: ({ signal }) => fetchCourseHub(id, days, undefined, signal),
      placeholderData: permittedPreviousData,
      retry: false,
      refetchInterval: (query) =>
        query.state.data?.repositories.some((r) => r.last_synced_at === null)
          ? FIRST_SYNC_POLL_MS
          : refreshOptions.refetchInterval,
    })
  )
}

function useCourseMutation<A, R>(fn: (args: A) => Promise<R>) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSettled: () =>
      Promise.all([client.invalidateQueries({ queryKey: COURSES_KEY }), refreshDashboard(client)]),
  })
}

export const useCreateCourse = () => useCourseMutation((name: string) => createCourse(name))
export const useRenameCourse = () =>
  useCourseMutation(({ id, name }: { id: number; name: string }) => renameCourse(id, name))
export const useDeleteCourse = () => useCourseMutation((id: number) => deleteCourse(id))
export const useImportToCourse = () =>
  useCourseMutation(({ id, text }: { id: number; text: string }) => importToCourse(id, text))
export const useRemoveFromCourse = () =>
  useCourseMutation(({ id, repositoryId }: { id: number; repositoryId: number }) =>
    removeFromCourse(id, repositoryId)
  )

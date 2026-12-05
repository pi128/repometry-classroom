import { describe, expect, it } from 'vitest'

import type { CourseHub } from './api'
import { classCsv } from './classCsv'

const figure = { median: null, n: 0 }

function hub(): CourseHub {
  return {
    course: { id: 1, name: 'CS 4850', repositories: 1, created_at: '2026-12-05T00:00:00Z' },
    since: '2026-06-08T00:00:00Z',
    until: '2026-12-05T00:00:00Z',
    hidden: 0,
    repositories: [
      {
        id: 7,
        owner: 'team-a',
        name: 'app',
        label: 'SP-1 "Alpha", the best',
        last_synced_at: '2026-12-05T10:00:00Z',
        cycle_time: figure,
        time_to_first_review: figure,
        merged_prs: 3,
        merged_unreviewed: 0,
        commits: 40,
        issues_opened: 0,
        issues_closed: 0,
        issues_open: 0,
        people: 2,
        prs_opened: 5,
        reviews: 4,
        contributors: [
          {
            identity: 'a',
            login: 'ada',
            avatar_url: null,
            email_only: false,
            commits: 30,
            prs_opened: 4,
            prs_merged: 3,
            reviews: 1,
          },
          {
            identity: 'b',
            login: '=HYPERLINK("x")',
            avatar_url: null,
            email_only: true,
            commits: 10,
            prs_opened: 1,
            prs_merged: 0,
            reviews: 3,
          },
        ],
      },
    ],
  }
}

describe('classCsv', () => {
  it('writes a project row then one row per student', () => {
    const lines = classCsv(hub()).trim().split('\n')
    expect(lines[0]).toBe(
      'team,repository,student,commits,prs_opened,prs_merged,reviews,last_synced'
    )
    expect(lines[1]).toBe(
      '"SP-1 ""Alpha"", the best",team-a/app,(whole project),40,5,3,4,2026-12-05T10:00:00Z'
    )
    expect(lines[2]).toBe('"SP-1 ""Alpha"", the best",team-a/app,ada,30,4,3,1,')
    expect(lines).toHaveLength(4)
  })

  it('neutralises cells a spreadsheet would run as a formula', () => {
    const line = classCsv(hub()).trim().split('\n')[3]
    expect(line).toContain(`"'=HYPERLINK(""x"")"`)
  })
})

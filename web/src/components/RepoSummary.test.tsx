import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { OVERVIEW } from '../test/render'
import RepoSummary from './RepoSummary'

describe('repository summary dates', () => {
  it.each(['bad-date', ''])(
    'explains invalid dates (%s) without displaying Invalid Date',
    (date) => {
      render(
        <RepoSummary summary={{ ...OVERVIEW.summary, github_created_at: date, pushed_at: date }} />
      )

      expect(screen.getByTitle('Creation date is invalid')).toHaveTextContent('n/a')
      expect(screen.getByTitle('Last push date is invalid')).toHaveTextContent('n/a')
      expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument()
    }
  )

  it('preserves the reasons for dates GitHub did not report', () => {
    render(
      <RepoSummary summary={{ ...OVERVIEW.summary, github_created_at: null, pushed_at: null }} />
    )

    expect(screen.getByTitle('Creation date not reported')).toHaveTextContent('n/a')
    expect(screen.getByTitle('No pushes recorded')).toHaveTextContent('n/a')
  })
})

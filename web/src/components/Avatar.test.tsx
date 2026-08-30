import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import Avatar from './Avatar'

describe('Avatar', () => {
  it('renders an https avatar', () => {
    render(<Avatar login="octocat" url="https://avatars.githubusercontent.com/u/583" />)
    expect(screen.getByRole('presentation', { hidden: true })).toHaveAttribute(
      'src',
      'https://avatars.githubusercontent.com/u/583'
    )
  })

  const rejected: Array<[string | null, string]> = [
    ['http://insecure.example/a.png', 'mixed content on a deployed instance'],
    ['data:image/png;base64,AAAA', 'an arbitrarily large inline payload'],
    ['javascript:alert(1)', 'a scheme that has no business in an src'],
    [null, 'no avatar at all'],
  ]

  it.each(rejected)('falls back to an initial for %s', (url) => {
    const { container } = render(<Avatar login="octocat" url={url} />)
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText('O')).toBeInTheDocument()
  })
})

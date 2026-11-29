import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AppHeader, HeadlinePanel, ListRow } from './layout'

describe('shared layout pieces', () => {
  it('headline panel shows label, figure, badge and detail', () => {
    render(
      <HeadlinePanel
        label="Balance due"
        value="KES 8,000.00"
        badge="Overdue"
        detail="Overdue since 10 Oct 2026"
      />,
    )

    for (const text of ['Balance due', 'KES 8,000.00', 'Overdue', 'Overdue since 10 Oct 2026']) {
      expect(screen.getByText(text)).toBeTruthy()
    }
  })

  it('header shows the initial, title and subtitle', () => {
    render(<AppHeader title="Example Properties" subtitle="Hello, Sam" />)

    expect(screen.getByText('E')).toBeTruthy()
    expect(screen.getByText('Example Properties').className).toContain('truncate')
    expect(screen.getByText('Hello, Sam')).toBeTruthy()
  })

  it('a row with an address is a link that opens in a new tab', () => {
    render(
      <ul>
        <ListRow title="Lease.pdf" href="https://example.com/lease.pdf" />
      </ul>,
    )

    expect(screen.getByRole('link').getAttribute('target')).toBe('_blank')
  })

  it('a row without an address is not a link, and shows its parts', () => {
    render(
      <ul>
        <ListRow title="October 2026" subtitle="due 10 Oct" value="KES 8,000.00" />
      </ul>,
    )

    expect(screen.queryByRole('link')).toBeNull()
    for (const text of ['October 2026', 'due 10 Oct', 'KES 8,000.00']) {
      expect(screen.getByText(text)).toBeTruthy()
    }
  })
})

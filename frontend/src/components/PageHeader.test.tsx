import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { PageHeader } from './PageHeader'

describe('PageHeader', () => {
  it('makes the back link a full-size tap target', () => {
    render(
      <MemoryRouter>
        <PageHeader title="Add a tenant" backTo="/tenants" />
      </MemoryRouter>,
    )

    const back = screen.getByRole('link', { name: 'Back' })
    expect(back).toHaveAttribute('href', '/tenants')
    expect(back).toHaveClass('min-h-10')
  })

  it('shows no back link when there is nowhere to go back to', () => {
    render(
      <MemoryRouter>
        <PageHeader title="Tenants" />
      </MemoryRouter>,
    )

    expect(screen.queryByRole('link', { name: 'Back' })).not.toBeInTheDocument()
  })
})

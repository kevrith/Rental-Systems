import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { portalApi } from '@/api'
import { useAuthStore } from '@/store/auth-store'

import { PortalShell } from './PortalShell'

vi.mock('@/api', () => ({ portalApi: { home: vi.fn() } }))
// The install banner is its own feature and needs browser APIs jsdom lacks.
vi.mock('@/components/InstallPrompt', () => ({ InstallPrompt: () => null }))

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/portal']}>
        <PortalShell />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useAuthStore.setState({ user: { full_name: 'Sam Tenant', role: 'tenant' } as never })
})

afterEach(() => {
  useAuthStore.setState({ user: null })
})

describe('PortalShell', () => {
  it('names the organisation and greets the tenant', async () => {
    vi.mocked(portalApi.home).mockResolvedValue({
      organization_name: 'Example Properties',
    } as never)
    renderShell()

    expect(await screen.findByText('Example Properties')).toBeTruthy()
    expect(screen.getByText('Hello, Sam')).toBeTruthy()
  })

  it('still renders header and tabs when home fails', async () => {
    vi.mocked(portalApi.home).mockRejectedValue(new Error('offline'))
    renderShell()

    expect(await screen.findByText('Tenant portal')).toBeTruthy()
    for (const tab of ['Home', 'Payments', 'Documents', 'Requests', 'Signature']) {
      expect(screen.getByRole('link', { name: tab })).toBeTruthy()
    }
    expect(screen.getByRole('button', { name: 'Log out' })).toBeTruthy()
  })
})

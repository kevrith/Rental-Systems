import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { paymentsApi } from '@/api'
import { useAuthStore } from '@/store/auth-store'

import { PendingApprovalPanel } from './PendingApprovalPanel'

vi.mock('@/api', () => ({
  paymentsApi: { pendingApproval: vi.fn(), approve: vi.fn(), reject: vi.fn() },
}))

const claim = {
  id: 'p1',
  amount: '4000.00',
  reference_code: 'PMT-1',
  claimed_code: 'TKS1A2B3C4',
  tenant_name: 'Sam Tenant',
  unit_number: 'B4',
  recorded_by_name: 'Sam Tenant',
  created_at: '2026-11-08T09:00:00Z',
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <PendingApprovalPanel />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useAuthStore.setState({ user: { permissions: ['payment:approve'] } as never })
})

afterEach(() => {
  useAuthStore.setState({ user: null })
})

describe('PendingApprovalPanel', () => {
  it('shows the code a tenant sent, and does not call it cash', async () => {
    vi.mocked(paymentsApi.pendingApproval).mockResolvedValue([claim] as never)
    renderPanel()

    expect(await screen.findByText('1 payment needs your approval')).toBeTruthy()
    expect(screen.getByText(/M-Pesa code TKS1A2B3C4 · sent by the tenant/)).toBeTruthy()
    expect(screen.queryByText(/cash/i)).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(screen.getByText('Reject this M-Pesa payment?')).toBeTruthy()
  })

  it('warns when two tenants sent the same code', async () => {
    vi.mocked(paymentsApi.pendingApproval).mockResolvedValue([
      claim,
      { ...claim, id: 'p2', reference_code: 'PMT-2', tenant_name: 'Alex Other', unit_number: 'C1' },
    ] as never)
    renderPanel()

    expect(await screen.findAllByText(/Another waiting payment has this same code/)).toHaveLength(2)
  })

  it('still describes held cash as cash', async () => {
    vi.mocked(paymentsApi.pendingApproval).mockResolvedValue([
      { ...claim, claimed_code: null, recorded_by_name: 'Jane' },
    ] as never)
    renderPanel()

    expect(await screen.findByText(/Cash · recorded by Jane/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(screen.getByText('Reject this cash payment?')).toBeTruthy()
  })
})

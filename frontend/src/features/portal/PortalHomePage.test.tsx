import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { portalApi } from '@/api'

import { PortalHomePage } from './PortalHomePage'

vi.mock('@/api', () => ({
  portalApi: { home: vi.fn(), invoices: vi.fn(), paymentMethods: vi.fn() },
}))

function renderOwing(nextDueDate: string) {
  vi.mocked(portalApi.home).mockResolvedValue({
    tenancy_id: 't1',
    balance: '8000.00',
    next_due_date: nextDueDate,
    organization_name: 'Acme',
  } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PortalHomePage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 10, 28, 12))
  vi.mocked(portalApi.invoices).mockResolvedValue([])
  vi.mocked(portalApi.paymentMethods).mockResolvedValue({ mpesa: false, bank_transfer: false } as never)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('PortalHomePage due date', () => {
  it('says a past due date is overdue', async () => {
    renderOwing('2026-10-10')
    expect(await screen.findByText('Overdue since 10 Oct 2026')).toBeTruthy()
  })

  it('says a due date still to come is due', async () => {
    renderOwing('2026-12-10')
    expect(await screen.findByText('Due 10 Dec 2026')).toBeTruthy()
  })

  it('does not call a bill overdue on the day it falls due', async () => {
    renderOwing('2026-11-28')
    expect(await screen.findByText('Due 28 Nov 2026')).toBeTruthy()
  })
})

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { portalApi } from '@/api'

import { PortalHomePage } from './PortalHomePage'

vi.mock('@/api', () => ({
  portalApi: { home: vi.fn(), invoices: vi.fn(), paymentMethods: vi.fn() },
}))

function renderOwing(nextDueDate: string, balance = '8000.00') {
  vi.mocked(portalApi.home).mockResolvedValue({
    tenancy_id: 't1',
    balance,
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

describe('PortalHomePage headline and invoices', () => {
  it('shows an overdue badge on a late balance', async () => {
    renderOwing('2026-10-10')

    expect(await screen.findByText('Balance due')).toBeTruthy()
    expect(screen.getByText('Overdue')).toBeTruthy()
  })

  it('never calls a cleared balance overdue', async () => {
    renderOwing('2026-10-10', '0.00')

    expect(await screen.findByText('Paid up')).toBeTruthy()
    expect(screen.queryByText(/overdue/i)).toBeNull()
  })

  it('names each invoice by month with its status', async () => {
    vi.mocked(portalApi.invoices).mockResolvedValue([
      {
        id: 'i1',
        reference_code: 'INV-1',
        status: 'pending',
        period_start: '2026-10-01',
        due_date: '2026-10-10',
        total: '8000.00',
        amount_paid: '0.00',
      },
    ] as never)
    renderOwing('2026-10-10')

    expect(await screen.findByText('October 2026')).toBeTruthy()
    // Once on the headline panel, once on the invoice itself.
    expect(screen.getAllByText('Overdue').length).toBe(2)
  })
})

describe('PortalHomePage part-paid invoice', () => {
  it('shows what is left to pay, from the fields the portal sends', async () => {
    vi.mocked(portalApi.invoices).mockResolvedValue([
      {
        id: 'i2',
        reference_code: 'INV-2',
        status: 'partially_paid',
        period_start: '2026-09-01',
        due_date: '2026-09-10',
        total: '8000.00',
        amount_paid: '5000.00',
      },
    ] as never)
    renderOwing('2026-10-10')

    expect(await screen.findByText('balance KES 3,000.00')).toBeTruthy()
  })
})

describe('PortalHomePage how to pay', () => {
  it('shows the landlords number instead of the generic sentence', async () => {
    vi.mocked(portalApi.paymentMethods).mockResolvedValue({
      mpesa: false,
      bank_transfer: false,
      instructions: { kind: 'phone', number: '0700000000', account_number: null },
    })
    renderOwing('2026-12-10')

    expect(await screen.findByText('How to pay')).toBeTruthy()
    expect(screen.getByText('0700000000')).toBeTruthy()
    expect(screen.queryByText(/the way you normally do/)).toBeNull()
  })

  it('keeps the generic sentence when the landlord has entered nothing', async () => {
    renderOwing('2026-12-10')

    expect(await screen.findByText(/the way you normally do/)).toBeTruthy()
    expect(screen.queryByText('How to pay')).toBeNull()
  })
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

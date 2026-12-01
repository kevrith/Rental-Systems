import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { organizationApi, subscriptionApi } from '@/api'
import type { Subscription } from '@/api/types'
import { shortDate } from '@/lib/format'

import { BillingSettingsPage } from './BillingSettingsPage'

vi.mock('@/api', () => ({
  organizationApi: { me: vi.fn() },
  subscriptionApi: {
    plans: vi.fn(),
    current: vi.fn(),
    invoices: vi.fn(),
    checkout: vi.fn(),
    cancel: vi.fn(),
  },
}))

const starter: Subscription = {
  id: 'sub-1',
  plan: 'starter',
  interval: 'monthly',
  status: 'active',
  amount: '2000.00',
  current_period_start: '2020-01-01',
  current_period_end: '2099-01-31',
  next_billing_date: '2099-02-01',
  card_last4: '4081',
  card_brand: 'visa',
  failed_attempts: 0,
  grace_ends_at: null,
  cancelled_at: null,
}

function renderPage(
  subscription: Subscription | null,
  organization: Record<string, unknown> = { access_state: 'paid', access_source: 'payment' },
) {
  vi.mocked(organizationApi.me).mockResolvedValue(organization)
  vi.mocked(subscriptionApi.plans).mockResolvedValue([
    { id: 'starter', monthly: '2000.00', annual: '20000.00' },
  ] as never)
  vi.mocked(subscriptionApi.current).mockResolvedValue(subscription)
  vi.mocked(subscriptionApi.invoices).mockResolvedValue([])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BillingSettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Billing: paying for the plan you are already on', () => {
  it('is not offered while the subscription is paid up', async () => {
    renderPage(starter)

    expect(await screen.findByRole('button', { name: 'Current plan' })).toBeDisabled()
  })

  it.each(['past_due', 'lapsed'] as const)('is offered when it is %s', async (status) => {
    renderPage({ ...starter, status })

    expect(await screen.findByRole('button', { name: 'Choose' })).toBeEnabled()
  })

  it('is not offered while a cancelled subscription still has paid days left', async () => {
    // Paying now would start a new period today and throw those days away.
    renderPage({ ...starter, status: 'cancelled', cancelled_at: '2020-01-10T00:00:00Z' })

    expect(await screen.findByRole('button', { name: 'Current plan' })).toBeDisabled()
  })

  it('is offered once a cancelled subscription has run out', async () => {
    renderPage({
      ...starter,
      status: 'cancelled',
      cancelled_at: '2020-01-10T00:00:00Z',
      current_period_end: '2020-01-31',
    })

    expect(await screen.findByRole('button', { name: 'Choose' })).toBeEnabled()
  })

  it('says a cancelled subscription has ended once its last day has passed', async () => {
    renderPage({
      ...starter,
      status: 'cancelled',
      cancelled_at: '2020-01-10T00:00:00Z',
      current_period_end: '2020-01-31',
    })

    expect(await screen.findByText(/Your subscription ended on/)).toBeInTheDocument()
    expect(screen.queryByText(/You keep full access/)).toBeNull()
  })
})

describe('Billing: free access and unpaid accounts', () => {
  it.each([
    [null, 'Free forever'],
    ['2099-01-31', `Free until ${shortDate('2099-01-31')}`],
  ])('offers no payment while a gift runs (until %s)', async (access_until, words) => {
    renderPage(starter, { access_state: 'gift', access_source: 'gift', access_until })

    expect(await screen.findByText(words)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Choose|Current plan/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Cancel subscription' })).toBeNull()
  })

  it('only warns while a failed payment is still in grace', async () => {
    renderPage(
      { ...starter, status: 'lapsed' },
      { access_state: 'grace', access_source: 'payment', grace_ends_on: '2099-02-07' },
    )

    expect(await screen.findByText('We could not charge your card')).toBeInTheDocument()
    expect(screen.queryByText('Your subscription is unpaid')).toBeNull()
  })

  it('says the subscription is unpaid once the account is read-only', async () => {
    renderPage(
      { ...starter, status: 'lapsed' },
      { access_state: 'read_only', access_source: 'payment', is_read_only: true },
    )

    expect(await screen.findByText('Your subscription is unpaid')).toBeInTheDocument()
  })
})

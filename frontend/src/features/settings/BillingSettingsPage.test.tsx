import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { organizationApi, subscriptionApi } from '@/api'
import type { AddonSummary, Subscription, SubscriptionInvoice } from '@/api/types'
import { kes, shortDate } from '@/lib/format'

import { BillingSettingsPage } from './BillingSettingsPage'

vi.mock('@/api', () => ({
  organizationApi: { me: vi.fn() },
  subscriptionApi: {
    quotes: vi.fn(),
    addons: vi.fn(),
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
  auto_renews: true,
}

function quoteFor(units: number, included = 10, rate = 150, monthly = 2000, plan = 'starter') {
  const extra = Math.max(0, units - included)
  const row = (base: number, months: number) => ({
    extra_cost: String(extra * rate * months),
    total: String(base + extra * rate * months),
  })
  return {
    plan,
    units,
    included,
    extra_units: extra,
    extra_unit_monthly: String(rate),
    monthly: row(monthly, 1),
    annual: row(monthly * 10, 10),
  }
}

function renderPage(
  subscription: Subscription | null,
  organization: Record<string, unknown> = { access_state: 'paid', access_source: 'payment' },
  quotes = [quoteFor(3)],
  invoices: SubscriptionInvoice[] = [],
  addons: AddonSummary = { items: [], monthly_total: '0' },
) {
  vi.mocked(organizationApi.me).mockResolvedValue(organization)
  vi.mocked(subscriptionApi.quotes).mockResolvedValue(quotes)
  vi.mocked(subscriptionApi.current).mockResolvedValue(subscription)
  vi.mocked(subscriptionApi.invoices).mockResolvedValue(invoices)
  vi.mocked(subscriptionApi.addons).mockResolvedValue(addons)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BillingSettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Billing: add-ons', () => {
  const analytics = {
    key: 'analytics',
    name: 'Advanced analytics',
    monthly: '800.00',
    started_on: '2026-12-10',
  }

  it('lists the add-ons on the account, what they add, and who to ask', async () => {
    renderPage(starter, undefined, undefined, [], {
      items: [
        analytics,
        { ...analytics, key: 'vacancy_portal', name: 'Vacancy marketing portal', monthly: '300.00' },
      ],
      monthly_total: '1100.00',
    })

    expect(await screen.findByText('Advanced analytics')).toBeTruthy()
    expect(screen.getByText('Vacancy marketing portal')).toBeTruthy()
    expect(screen.getByText(`${kes('800.00')} a month`)).toBeTruthy()
    expect(screen.getByText(`Add-ons add ${kes('1100.00')} to each renewal.`)).toBeTruthy()
    expect(screen.getByText('Contact RentFlow to change your add-ons.')).toBeTruthy()
  })

  it('shows no add-ons section when there are none', async () => {
    renderPage(starter)

    await screen.findByRole('button', { name: 'Current plan' })
    expect(screen.queryByText('Contact RentFlow to change your add-ons.')).toBeNull()
  })
})

describe('Billing: paying for the plan you are already on', () => {
  it('is not offered while the subscription is paid up', async () => {
    renderPage(starter)

    expect(await screen.findByRole('button', { name: 'Current plan' })).toBeDisabled()
  })

  it.each(['past_due', 'lapsed'] as const)('is offered when it is %s', async (status) => {
    renderPage({ ...starter, status, auto_renews: status === 'past_due' || status === 'lapsed' })

    expect(await screen.findByRole('button', { name: 'Pay now' })).toBeEnabled()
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

    expect(await screen.findByRole('button', { name: 'Pay now' })).toBeEnabled()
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
    expect(screen.queryByRole('button', { name: /Pay now|Current plan/ })).toBeNull()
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

describe('Billing: extra units and M-PESA', () => {
  const paid = { access_state: 'paid', access_source: 'payment' }

  it('says how many units are over and what that costs before paying', async () => {
    renderPage(null, paid, [quoteFor(13)])

    expect(
      await screen.findByText(`Your units: 13. 3 over the 10 included: ${kes('450')}`),
    ).toBeInTheDocument()
    expect(screen.getByText(kes('2450'))).toBeInTheDocument()
    expect(screen.getByText('Card or M-PESA')).toBeInTheDocument()
  })

  it('says nothing is extra when within the plan', async () => {
    renderPage(null, paid, [quoteFor(4)])

    expect(await screen.findByText('Your units: 4. Within the 10 included.')).toBeInTheDocument()
  })

  it('offers card only above the M-PESA limit', async () => {
    renderPage(null, paid, [quoteFor(10, 10, 150, 200000, 'business')])

    expect(await screen.findByText('Card only')).toBeInTheDocument()
  })

  it('lets someone who pays by M-PESA pay for the same plan again', async () => {
    renderPage({ ...starter, auto_renews: false, card_last4: null }, paid)

    expect(await screen.findByRole('button', { name: 'Pay now' })).toBeEnabled()
    expect(screen.getByText('Pay by')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel subscription' })).toBeNull()
  })

  it('shows a card payer the next charge including extras', async () => {
    renderPage(starter, paid, [quoteFor(13)])

    const row = (await screen.findByText('Next charge amount')).parentElement as HTMLElement
    expect(row).toHaveTextContent(kes('2450'))
  })
})

describe('Billing: someone who pays by hand', () => {
  const byHand = { ...starter, auto_renews: false, card_last4: null, card_brand: null }

  it('is shown the next payment with extras, not just the plan price', async () => {
    renderPage(byHand, { access_state: 'paid', access_source: 'payment' }, [quoteFor(13)])

    const row = (await screen.findByText('Next payment amount')).parentElement as HTMLElement
    expect(row).toHaveTextContent(kes('2450'))
  })

  it.each([
    ['grace', 'Payment due'],
    ['read_only', 'Unpaid'],
  ])('is not called active once the account is in %s', async (access_state, badge) => {
    renderPage(byHand, { access_state, access_source: 'payment' })

    expect(await screen.findByText(badge)).toBeInTheDocument()
    expect(screen.queryByText('Active')).toBeNull()
  })

  it('is active while paid up', async () => {
    renderPage(byHand, { access_state: 'paid', access_source: 'payment' })

    expect(await screen.findByText('Active')).toBeInTheDocument()
  })
})

function invoiceRow(changes: Partial<SubscriptionInvoice> = {}): SubscriptionInvoice {
  return {
    id: 'inv-1',
    reference_code: 'SUB-0001',
    period_start: '2026-12-01',
    period_end: '2026-12-31',
    amount: '2000.00',
    status: 'paid',
    attempts: 0,
    paid_at: '2026-12-01T09:00:00Z',
    failure_reason: null,
    created_at: '2026-12-01T09:00:00Z',
    source: 'paystack',
    method: null,
    external_reference: null,
    ...changes,
  }
}

describe('Billing history: payments made directly to RentFlow', () => {
  it.each([
    ['mpesa', 'Paid to RentFlow directly (M-PESA)'],
    ['bank', 'Paid to RentFlow directly (bank)'],
    ['cash', 'Paid to RentFlow directly (cash)'],
  ] as const)('says how a %s payment arrived', async (method, label) => {
    renderPage(starter, undefined, undefined, [
      invoiceRow({ source: 'direct', method, external_reference: method === 'cash' ? null : 'QK12AB34' }),
    ])

    expect(await screen.findByText(label)).toBeInTheDocument()
    if (method !== 'cash') expect(screen.getByText('QK12AB34')).toBeInTheDocument()
  })

  it('calls a voided payment cancelled by RentFlow, without a reason', async () => {
    renderPage(starter, undefined, undefined, [
      invoiceRow({ source: 'direct', method: 'mpesa', external_reference: 'QK12AB34', status: 'void' }),
    ])

    expect(await screen.findByText('Cancelled by RentFlow')).toBeInTheDocument()
    expect(screen.queryByText('Paid to RentFlow directly (M-PESA)')).toBeNull()
  })

  it('still shows why a card payment failed', async () => {
    renderPage(starter, undefined, undefined, [
      invoiceRow({ status: 'failed', failure_reason: 'Insufficient funds' }),
    ])

    expect(await screen.findByText('Insufficient funds')).toBeInTheDocument()
    expect(screen.queryByText(/Paid to RentFlow directly/)).toBeNull()
  })
})

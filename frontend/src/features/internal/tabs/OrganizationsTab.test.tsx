import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import { OrganizationsTab } from '@/features/internal/tabs/OrganizationsTab'
import { API_BASE_URL } from '@/lib/api-client'
import { shortDate } from '@/lib/format'

const base = {
  subscription_plan: 'trial',
  operating_mode: 'owner',
  is_active: true,
  trial_ends_at: null,
  is_trial_expired: false,
  created_at: '2026-01-01T00:00:00Z',
  suspended_at: null,
  owner_id: 'u-owner',
  owner_phone_verified: false,
  owner_name: 'Jane Wanjiru',
  owner_email: 'jane@example.com',
  owner_phone: '+254712345678',
  unit_count: 4,
  tenant_count: 3,
  user_count: 2,
}
const onTrial = {
  ...base,
  id: 'o1',
  name: 'Acacia Rentals',
  access_state: 'trial',
  access_source: 'trial',
  access_until: '2027-01-31',
}
const gifted = {
  ...base,
  id: 'o2',
  name: 'Baobab Homes',
  access_state: 'gift',
  access_source: 'gift',
  access_until: null,
}

const verifiedRow = {
  ...onTrial,
  id: 'o4',
  name: 'Cedar Lettings',
  owner_id: 'u-verified',
  owner_phone_verified: true,
}

const staffRow = {
  ...base,
  id: 'o3',
  name: 'RentFlow Platform',
  access_state: 'gift',
  access_source: 'gift',
  access_until: null,
  is_staff_organization: true,
}

let sent: unknown
const server = setupServer(
  http.get(`${API_BASE_URL}/internal/organizations/detail`, () =>
    HttpResponse.json([onTrial, gifted, staffRow, verifiedRow]),
  ),
  http.post(`${API_BASE_URL}/internal/users/u-owner/phone-code`, () =>
    HttpResponse.json({
      code: '482913',
      message: 'Hi Jane, your RentFlow phone verification code is 482913.',
      phone_number: '254712345678',
      recipient_name: 'Jane Wanjiru',
      expires_in_seconds: 600,
    }),
  ),
  http.post(`${API_BASE_URL}/internal/organizations/o1/gift`, async ({ request }) => {
    sent = await request.json()
    return HttpResponse.json({})
  }),
  http.post(`${API_BASE_URL}/internal/organizations/o2/gift/end`, async ({ request }) => {
    sent = await request.json()
    return HttpResponse.json({ detail: 'This account has no gift to end' }, { status: 409 })
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  server.resetHandlers()
  sent = undefined
})
afterAll(() => server.close())

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <OrganizationsTab />
    </QueryClientProvider>,
  )
}

async function row(name: string) {
  return (await screen.findByText(name)).closest('tr') as HTMLElement
}

describe('free access on the organisations screen', () => {
  it('shows how long each account has', async () => {
    renderTab()

    expect(within(await row('Acacia Rentals')).getByText(
      `Trial until ${shortDate('2027-01-31')}`,
    )).toBeInTheDocument()
    expect(within(await row('Baobab Homes')).getByText('Free forever')).toBeInTheDocument()
  })

  it('gives a gift for the chosen length, with a reason', async () => {
    const user = userEvent.setup()
    renderTab()

    await user.click(within(await row('Acacia Rentals')).getByRole('button', { name: 'Gift' }))
    const submit = screen.getByRole('button', { name: 'Give gift' })
    expect(submit).toBeDisabled()

    await user.selectOptions(screen.getByLabelText(/how long/i), 'forever')
    await user.type(screen.getByLabelText(/reason/i), 'Frie')
    expect(submit).toBeDisabled()
    await user.type(screen.getByLabelText(/reason/i), 'nd')
    await user.click(submit)

    await expect.poll(() => sent).toEqual({ duration: 'forever', reason: 'Friend' })
  })

  it('ends a gift after saying what happens next, and shows a refusal', async () => {
    const user = userEvent.setup()
    renderTab()

    await user.click(within(await row('Baobab Homes')).getByRole('button', { name: 'End gift' }))
    expect(screen.getByText(/keeps full access for 14 more days/i)).toBeInTheDocument()

    await user.type(screen.getByLabelText(/reason/i), 'Asked to stop')
    await user.click(screen.getByRole('button', { name: 'End the gift' }))

    expect(await screen.findByText('This account has no gift to end')).toBeInTheDocument()
    expect(sent).toEqual({ reason: 'Asked to stop' })
  })

  it('offers no gift to the staff organisation', async () => {
    renderTab()

    const staff = within(await row('RentFlow Platform'))

    expect(staff.queryByRole('button', { name: /gift/i })).toBeNull()
    expect(staff.getByRole('button', { name: 'Plan' })).toBeInTheDocument()
  })

  it('does not offer a plan the server does not have', async () => {
    renderTab()
    await row('Acacia Rentals')

    expect(screen.queryByRole('option', { name: 'Free' })).toBeNull()
  })
})

describe('recording a payment from the organisations screen', () => {
  it('is offered on an ordinary account and opens the form', async () => {
    const user = userEvent.setup()
    renderTab()

    await user.click(within(await row('Acacia Rentals')).getByRole('button', { name: 'Record payment' }))

    expect(screen.getByRole('heading', { name: /record a payment from acacia rentals/i })).toBeInTheDocument()
  })

  it('is not offered while the account has free access, or on the staff organisation', async () => {
    renderTab()

    expect(within(await row('Baobab Homes')).queryByRole('button', { name: 'Record payment' })).toBeNull()
    expect(within(await row('RentFlow Platform')).queryByRole('button', { name: 'Record payment' })).toBeNull()
  })
})

describe('proving an owner phone number', () => {
  async function expand(name: string) {
    const user = userEvent.setup()
    renderTab()
    await user.click(within(await row(name)).getByRole('button', { name }))
    return user
  }

  it('says the phone is not verified and makes a code to send to the owner', async () => {
    const user = await expand('Acacia Rentals')

    expect(screen.getByText('Not verified')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Verify phone' }))
    await user.click(screen.getByRole('button', { name: 'Make a code' }))

    expect(await screen.findByText('482913')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /whatsapp/i })).toHaveAttribute(
      'href',
      expect.stringContaining('254712345678'),
    )
  })

  it('shows a verified phone as verified and offers no code', async () => {
    await expand('Cedar Lettings')

    expect(screen.getByText('Verified')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Verify phone' })).toBeNull()
  })
})

describe('on a phone', () => {
  const original = window.matchMedia
  beforeAll(() => {
    window.matchMedia = ((query: string) => ({
      matches: true,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia
  })
  afterAll(() => {
    window.matchMedia = original
  })

  it('lists each organisation as a card with its actions in reach', async () => {
    const user = userEvent.setup()
    renderTab()

    const card = (await screen.findByText('Acacia Rentals')).closest('li') as HTMLElement
    expect(screen.queryByRole('table')).toBeNull()
    expect(within(card).getByRole('button', { name: 'Gift' })).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Plan' })).toBeInTheDocument()

    await user.click(within(card).getByRole('button', { name: 'Gift' }))
    expect(screen.getByRole('button', { name: 'Give gift' })).toBeInTheDocument()
  })

  it('keeps the phone check reachable inside the opened card', async () => {
    const user = userEvent.setup()
    renderTab()

    const card = (await screen.findByText('Acacia Rentals')).closest('li') as HTMLElement
    await user.click(within(card).getByRole('button', { name: 'Acacia Rentals' }))
    expect(within(card).getByText('Not verified')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Verify phone' })).toBeInTheDocument()
  })
})

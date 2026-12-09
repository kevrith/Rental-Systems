import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import type { OrgDetail, SubscriptionPayment } from '@/api/types'
import { API_BASE_URL } from '@/lib/api-client'
import { kes, shortDate } from '@/lib/format'

import { OrganizationPayments } from './OrganizationPayments'

const org = { id: 'o1', name: 'Acacia Rentals' } as OrgDetail
const url = `${API_BASE_URL}/internal/organizations/o1/subscription-payments`

function payment(changes: Partial<SubscriptionPayment>): SubscriptionPayment {
  return {
    id: 'p1',
    reference_code: 'SUB-0001',
    source: 'direct',
    method: 'mpesa',
    external_reference: 'QK12AB34',
    amount: '6000.00',
    plan: 'starter',
    period_start: '2027-02-01',
    period_end: '2027-04-30',
    received_on: '2027-01-30',
    status: 'paid',
    void_reason: null,
    recorded_by_name: 'Kelvin',
    can_void: false,
    ...changes,
  }
}

let rows: SubscriptionPayment[] = []
let voided: unknown
let voidRefusal: string | null = null

const server = setupServer(
  http.get(url, () => HttpResponse.json(rows)),
  http.post(`${url}/:id/void`, async ({ request, params }) => {
    voided = { id: params.id, body: await request.json() }
    if (voidRefusal) return HttpResponse.json({ detail: voidRefusal }, { status: 409 })
    return HttpResponse.json({})
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  server.resetHandlers()
  rows = []
  voided = undefined
  voidRefusal = null
})
afterAll(() => server.close())

function renderList() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <OrganizationPayments org={org} />
    </QueryClientProvider>,
  )
}

describe('Payments to RentFlow', () => {
  it('says so when there are none', async () => {
    renderList()

    expect(await screen.findByText(/no payments yet/i)).toBeInTheDocument()
  })

  it('lists where each came from, how much, and under what reference', async () => {
    rows = [
      payment({}),
      payment({
        id: 'p2',
        reference_code: 'SUB-0002',
        source: 'paystack',
        method: null,
        external_reference: null,
        amount: '2000.00',
        recorded_by_name: null,
        received_on: '2026-12-01',
      }),
    ]
    renderList()

    const direct = (await screen.findByText('QK12AB34')).closest('tr') as HTMLElement
    expect(within(direct).getByText('M-PESA, recorded by hand')).toBeInTheDocument()
    expect(within(direct).getByText(kes('6000.00'))).toBeInTheDocument()
    expect(within(direct).getByText(shortDate('2027-01-30'))).toBeInTheDocument()
    expect(within(direct).getByText('Kelvin')).toBeInTheDocument()

    const paystack = screen.getByText('SUB-0002').closest('tr') as HTMLElement
    expect(within(paystack).getByText('Paystack')).toBeInTheDocument()
  })

  it('offers Void only on the payment that can be voided', async () => {
    rows = [
      payment({ id: 'p2', external_reference: 'QK00000002', can_void: true }),
      payment({ id: 'p1', external_reference: 'QK00000001', can_void: false }),
    ]
    renderList()

    await screen.findByText('QK00000002')

    expect(screen.getAllByRole('button', { name: 'Void' })).toHaveLength(1)
    const latest = screen.getByText('QK00000002').closest('tr') as HTMLElement
    expect(within(latest).getByRole('button', { name: 'Void' })).toBeInTheDocument()
  })

  it('shows a voided payment as cancelled, with its reason and no button', async () => {
    rows = [payment({ status: 'void', void_reason: 'Wrong customer' })]
    renderList()

    const row = (await screen.findByText('QK12AB34')).closest('tr') as HTMLElement
    expect(within(row).getByText('Cancelled')).toBeInTheDocument()
    expect(within(row).getByText('Wrong customer')).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: 'Void' })).toBeNull()
  })

  it('asks for a reason before voiding, and sends it', async () => {
    rows = [payment({ id: 'p9', can_void: true })]
    const user = userEvent.setup()
    renderList()

    await user.click(await screen.findByRole('button', { name: 'Void' }))
    const confirm = screen.getByRole('button', { name: 'Void payment' })
    expect(confirm).toBeDisabled()

    await user.type(screen.getByLabelText(/reason/i), 'Wrong customer')
    await user.click(confirm)

    await expect.poll(() => voided).toEqual({ id: 'p9', body: { reason: 'Wrong customer' } })
  })

  it('shows why a void was refused', async () => {
    voidRefusal = 'Void the newer payment first'
    rows = [payment({ id: 'p9', can_void: true })]
    const user = userEvent.setup()
    renderList()

    await user.click(await screen.findByRole('button', { name: 'Void' }))
    await user.type(screen.getByLabelText(/reason/i), 'Wrong customer')
    await user.click(screen.getByRole('button', { name: 'Void payment' }))

    expect(await screen.findByText('Void the newer payment first')).toBeInTheDocument()
  })
})

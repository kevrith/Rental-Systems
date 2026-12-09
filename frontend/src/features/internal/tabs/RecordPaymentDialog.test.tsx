import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import type { OrgDetail } from '@/api/types'
import { API_BASE_URL } from '@/lib/api-client'
import { shortDate, todayInNairobi } from '@/lib/format'

import { RecordPaymentDialog } from './RecordPaymentDialog'

const org = {
  id: 'o1',
  name: 'Acacia Rentals',
  subscription_plan: 'trial',
  access_state: 'trial',
  access_source: 'trial',
  access_until: '2027-01-31',
  is_staff_organization: false,
} as OrgDetail

const url = `${API_BASE_URL}/internal/organizations/o1/subscription-payments`

let previews: Record<string, unknown>[] = []
let saved: unknown
let saveRefusal: string | null = null
let previewRefusal: string | null = null

const server = setupServer(
  http.post(`${url}/preview`, async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>
    previews.push(body)
    if (previewRefusal) return HttpResponse.json({ detail: previewRefusal }, { status: 409 })
    const months = body.interval === 'annual' ? 12 : Number(body.months)
    // The account holds days to 31 Jan 2027, so the first month ends on 28 Feb.
    const end = `2027-${String(1 + months).padStart(2, '0')}-28`
    return HttpResponse.json({
      period_start: '2027-02-01',
      period_end: end,
      access_until: end,
      grace_ends_on: '2027-12-31',
    })
  }),
  http.post(url, async ({ request }) => {
    saved = await request.json()
    if (saveRefusal) return HttpResponse.json({ detail: saveRefusal }, { status: 409 })
    return HttpResponse.json({ id: 'p1' }, { status: 201 })
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  client.clear()
  server.resetHandlers()
  previews = []
  saved = undefined
  saveRefusal = null
  previewRefusal = null
})
afterAll(() => server.close())

// The app keeps answers for 30 seconds; the date a payment would give must never be one of them.
const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } })

function renderDialog(organization: OrgDetail = org, onClose = vi.fn()) {
  render(
    <QueryClientProvider client={client}>
      <RecordPaymentDialog org={organization} onClose={onClose} />
    </QueryClientProvider>,
  )
  return onClose
}

const amount = () => screen.getByLabelText(/amount received/i) as HTMLInputElement

describe('Record payment: reopening the form', () => {
  it('asks the server again instead of showing an answer it kept', async () => {
    const user = userEvent.setup()
    const first = render(
      <QueryClientProvider client={client}>
        <RecordPaymentDialog org={org} onClose={vi.fn()} />
      </QueryClientProvider>,
    )
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')
    await screen.findByText(/Paid until/)
    first.unmount()
    const asked = previews.length

    renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')
    await screen.findByText(/Paid until/)

    expect(previews.length).toBeGreaterThan(asked)
  })
})

describe('Record payment: the amount', () => {
  it('starts as the list price for the months chosen, and follows them', async () => {
    const user = userEvent.setup()
    renderDialog()

    expect(amount().value).toBe('2000')
    await user.selectOptions(screen.getByLabelText('Months'), '3')
    expect(amount().value).toBe('6000')
    await user.selectOptions(screen.getByLabelText('Plan'), 'professional')
    expect(amount().value).toBe('24000')
    await user.selectOptions(screen.getByLabelText('Billing'), 'annual')
    expect(amount().value).toBe('80000')
    expect(screen.queryByLabelText('Months')).toBeNull()
  })

  it('is left alone once staff have typed what was actually received', async () => {
    const user = userEvent.setup()
    renderDialog()

    await user.clear(amount())
    await user.type(amount(), '1900')
    await user.selectOptions(screen.getByLabelText('Months'), '2')

    expect(amount().value).toBe('1900')
  })

  it('is blank for Enterprise, which has no list price', async () => {
    const user = userEvent.setup()
    renderDialog()

    await user.selectOptions(screen.getByLabelText('Plan'), 'enterprise')

    expect(amount().value).toBe('')
  })
})

describe('Record payment: what it will give', () => {
  it('shows the date the account will be paid until, and refreshes it as the form changes', async () => {
    const user = userEvent.setup()
    renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')

    expect(await screen.findByText(`Paid until ${shortDate('2027-02-28')}`)).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Months'), '3')

    expect(await screen.findByText(`Paid until ${shortDate('2027-04-28')}`)).toBeInTheDocument()
    expect(previews.at(-1)).toMatchObject({ months: 3, amount: '6000' })
  })

  it('says when the days start only after a trial ends', async () => {
    const user = userEvent.setup()
    renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')

    expect(await screen.findByText(/starts after the trial ends/i)).toBeInTheDocument()
  })

  it('does not say that for an account that is already paying', async () => {
    const user = userEvent.setup()
    renderDialog({ ...org, access_state: 'paid', access_source: 'payment' })
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')

    await screen.findByText(/Paid until/)
    expect(screen.queryByText(/starts after the trial ends/i)).toBeNull()
  })

  it('shows the reason a payment cannot be recorded instead of a date', async () => {
    previewRefusal = 'That reference has already been recorded'
    const user = userEvent.setup()
    renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')

    expect(await screen.findByText('That reference has already been recorded')).toBeInTheDocument()
    expect(screen.queryByText(/Paid until/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeDisabled()
  })
})

describe('Record payment: saving', () => {
  it('waits for a reference and a date it can show, then sends exactly what was entered', async () => {
    const user = userEvent.setup()
    const onClose = renderDialog()
    const save = screen.getByRole('button', { name: 'Record payment' })
    expect(save).toBeDisabled()

    await user.selectOptions(screen.getByLabelText('Months'), '3')
    await user.type(screen.getByLabelText(/reference/i), 'QK')
    expect(save).toBeDisabled()
    await user.type(screen.getByLabelText(/reference/i), '12AB34')
    await screen.findByText(/Paid until/)
    expect(save).toBeEnabled()
    await user.click(save)

    await expect.poll(() => saved).toEqual({
      plan: 'starter',
      interval: 'monthly',
      months: 3,
      amount: '6000',
      method: 'mpesa',
      reference: 'QK12AB34',
      received_on: todayInNairobi(),
    })
    await expect.poll(() => onClose).toHaveBeenCalled()
  })

  it('does not ask again what the payment would give once it has been saved', async () => {
    // Asked again, the server would answer that the reference is already recorded.
    const user = userEvent.setup()
    const onClose = renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')
    await screen.findByText(/Paid until/)
    const asked = previews.length

    await user.click(screen.getByRole('button', { name: 'Record payment' }))
    await expect.poll(() => onClose).toHaveBeenCalled()

    expect(previews).toHaveLength(asked)
  })

  it('needs no reference for cash', async () => {
    const user = userEvent.setup()
    renderDialog()

    await user.selectOptions(screen.getByLabelText(/how it came/i), 'cash')
    await screen.findByText(/Paid until/)

    expect(screen.getByRole('button', { name: 'Record payment' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'Record payment' }))
    await expect.poll(() => saved).toMatchObject({ method: 'cash', reference: null })
  })

  it('cannot be dated in the future', async () => {
    renderDialog()

    expect(screen.getByLabelText(/date received/i)).toHaveAttribute('max', todayInNairobi())
  })

  it('shows a refusal and stays open', async () => {
    saveRefusal = 'The account is free of charge right now. End the gift before recording a payment.'
    const user = userEvent.setup()
    const onClose = renderDialog()
    await user.type(screen.getByLabelText(/reference/i), 'QK12AB34')
    await screen.findByText(/Paid until/)

    await user.click(screen.getByRole('button', { name: 'Record payment' }))

    expect(await screen.findByText(/End the gift before recording a payment/)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })
})

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { portalApi } from '@/api'
import type { PaymentInstructions } from '@/api/types'

import { HowToPay } from './HowToPay'

vi.mock('@/api', () => ({ portalApi: { claimPayment: vi.fn() } }))

const writeText = vi.fn()

function renderCard(instructions: PaymentInstructions, amount = '8000.00') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <HowToPay instructions={instructions} amount={amount} />
    </QueryClientProvider>,
  )
}

const PAYBILL: PaymentInstructions = { kind: 'paybill', number: '000000', account_number: 'B4' }

beforeEach(() => {
  writeText.mockReset().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  vi.mocked(portalApi.claimPayment).mockReset()
})

describe('HowToPay', () => {
  it.each([
    [PAYBILL, ['Pay Bill', 'Business number', 'Account number', '000000', 'B4']],
    [
      { kind: 'till', number: '000001', account_number: null } as PaymentInstructions,
      ['Buy Goods and Services', 'Till number', '000001'],
    ],
    [
      { kind: 'phone', number: '0700000000', account_number: null } as PaymentInstructions,
      ['Send Money', 'Phone number', '0700000000'],
    ],
  ])('shows the steps and numbers for %o', (instructions, texts) => {
    renderCard(instructions)

    for (const text of texts) expect(screen.getByText(text)).toBeTruthy()
  })

  it('copies a number, and the amount without commas or cents', async () => {
    renderCard(PAYBILL)

    fireEvent.click(screen.getByRole('button', { name: 'Copy Business number' }))
    fireEvent.click(screen.getByRole('button', { name: 'Copy Amount' }))

    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(2))
    expect(writeText.mock.calls).toEqual([['000000'], ['8000']])
  })

  it('offers no amount to copy when nothing is owed', () => {
    renderCard(PAYBILL, '0.00')

    expect(screen.queryByRole('button', { name: 'Copy Amount' })).toBeNull()
  })

  it('submits the pasted message and says the landlord will check it', async () => {
    vi.mocked(portalApi.claimPayment).mockResolvedValue({ claimed_code: 'TKS1A2B3C4' } as never)
    renderCard(PAYBILL)

    fireEvent.click(screen.getByRole('button', { name: 'I have paid' }))
    fireEvent.change(screen.getByLabelText(/M-Pesa code or message/), {
      target: { value: 'TKS1A2B3C4 Confirmed.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText(/Waiting for your landlord to check/)).toBeTruthy()
    expect(portalApi.claimPayment).toHaveBeenCalledWith({
      amount: '8000.00',
      code_or_message: 'TKS1A2B3C4 Confirmed.',
    })
  })

  it('says why a code was not taken', async () => {
    vi.mocked(portalApi.claimPayment).mockRejectedValue({
      response: { data: { detail: 'That M-Pesa code has already been sent or recorded' } },
    })
    renderCard(PAYBILL)

    fireEvent.click(screen.getByRole('button', { name: 'I have paid' }))
    fireEvent.change(screen.getByLabelText(/M-Pesa code or message/), {
      target: { value: 'TKS1A2B3C4' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText(/already been sent/)).toBeTruthy()
  })
})

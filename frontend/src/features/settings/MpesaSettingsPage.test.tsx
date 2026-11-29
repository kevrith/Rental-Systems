import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { organizationApi } from '@/api'

import { MpesaSettingsPage } from './MpesaSettingsPage'

vi.mock('@/api', () => ({
  organizationApi: { mpesaSetup: vi.fn(), saveMpesaSetup: vi.fn(), testMpesaSetup: vi.fn() },
}))

const setup = {
  mode: 'automated',
  shortcode: '000000',
  shortcode_type: 'paybill',
  store_number: null,
  phone_number: null,
  account_label: null,
  daraja_environment: 'sandbox',
  has_api_credentials: false,
  can_send_payouts: false,
  verified_at: null,
}

function renderPage() {
  vi.mocked(organizationApi.mpesaSetup).mockResolvedValue(setup as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MpesaSettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('M-Pesa settings: paybill or till', () => {
  it('asks for a store number only for a till, then saves both and shows them back', async () => {
    vi.mocked(organizationApi.saveMpesaSetup).mockResolvedValue({
      ...setup,
      shortcode_type: 'till',
      store_number: '000001',
    } as never)
    renderPage()

    const type = await screen.findByLabelText(/Short code type/)
    expect(screen.queryByLabelText(/Store number/)).toBeNull()

    fireEvent.change(type, { target: { value: 'till' } })
    fireEvent.change(screen.getByLabelText(/Store number/), { target: { value: '000001' } })
    // A till has no account number to quote.
    expect(screen.queryByLabelText(/Account number to quote/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(organizationApi.saveMpesaSetup).toHaveBeenCalledWith(
        expect.objectContaining({ shortcode_type: 'till', store_number: '000001' }),
      ),
    )
    expect(await screen.findByText(/Tenants will be told: Buy Goods, till 000000/)).toBeTruthy()
  })
})

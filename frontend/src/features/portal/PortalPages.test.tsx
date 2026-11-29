import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { portalApi } from '@/api'

import {
  PortalDocumentsPage,
  PortalMaintenancePage,
  PortalPaymentsPage,
  PortalSignaturePage,
} from './PortalPages'

vi.mock('@/api', () => ({
  portalApi: {
    payments: vi.fn(),
    documents: vi.fn(),
    maintenance: vi.fn(),
    getSignature: vi.fn(),
  },
}))
// Drawing needs a canvas, which jsdom does not have; the pad is tested on its own.
vi.mock('@/components/SignaturePad', () => ({ SignaturePad: () => null }))

function renderPage(page: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('tenant payments and documents', () => {
  it('lists a payment with amount, status and receipt', async () => {
    vi.mocked(portalApi.payments).mockResolvedValue([
      {
        id: 'p1',
        amount: '8000.00',
        method: 'mpesa',
        status: 'confirmed',
        mpesa_receipt: 'ABC123',
        paid_at: '2026-10-08T09:00:00Z',
        created_at: '2026-10-08T09:00:00Z',
        receipt_url: 'https://example.com/r.pdf',
      },
    ] as never)
    renderPage(<PortalPaymentsPage />)

    expect(screen.getByRole('heading', { level: 1, name: 'Payment history' })).toBeTruthy()
    expect(await screen.findByText('KES 8,000.00')).toBeTruthy()
    expect(screen.getByText('Confirmed')).toBeTruthy()
    expect(screen.getByText('M-Pesa')).toBeTruthy()
    expect(screen.getByRole('link', { name: /receipt/i }).getAttribute('href')).toBe(
      'https://example.com/r.pdf',
    )
  })

  it('links each document', async () => {
    vi.mocked(portalApi.documents).mockResolvedValue([
      {
        id: 'd1',
        category: 'lease',
        filename: 'Lease.pdf',
        url: 'https://example.com/lease.pdf',
        created_at: '2026-01-01T00:00:00Z',
      },
    ] as never)
    renderPage(<PortalDocumentsPage />)

    const link = await screen.findByRole('link', { name: /Lease\.pdf/ })
    expect(link.getAttribute('href')).toBe('https://example.com/lease.pdf')
  })
})

describe('tenant payment claims', () => {
  const claim = {
    id: 'p2',
    amount: '4000.00',
    method: 'mpesa',
    mpesa_receipt: null,
    claimed_code: 'TKS1A2B3C4',
    paid_at: null,
    created_at: '2026-11-08T09:00:00Z',
    receipt_url: null,
    failure_reason: null,
  }

  it('shows a claim as waiting, with its code', async () => {
    vi.mocked(portalApi.payments).mockResolvedValue([
      { ...claim, status: 'pending', requires_approval: true },
    ] as never)
    renderPage(<PortalPaymentsPage />)

    expect(await screen.findByText('Waiting')).toBeTruthy()
    expect(screen.getByText('TKS1A2B3C4')).toBeTruthy()
  })

  it('says why a claim was not accepted', async () => {
    vi.mocked(portalApi.payments).mockResolvedValue([
      { ...claim, status: 'cancelled', requires_approval: false, failure_reason: 'No such message' },
    ] as never)
    renderPage(<PortalPaymentsPage />)

    expect(await screen.findByText('Not accepted: No such message')).toBeTruthy()
  })
})

describe('tenant requests and signature', () => {
  it('puts Report in the page header', async () => {
    vi.mocked(portalApi.maintenance).mockResolvedValue([])
    renderPage(<PortalMaintenancePage />)

    expect(screen.getByRole('heading', { level: 1, name: 'Maintenance' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Report' })).toBeTruthy()
  })

  it('names the remove signature button', async () => {
    vi.mocked(portalApi.getSignature).mockResolvedValue({
      signature: 'data:image/png;base64,AAAA',
    } as never)
    renderPage(<PortalSignaturePage />)

    expect(await screen.findByRole('button', { name: 'Remove signature' })).toBeTruthy()
  })
})

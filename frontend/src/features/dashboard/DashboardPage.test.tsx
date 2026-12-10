import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { API_BASE_URL } from '@/lib/api-client'
import { useAuthStore } from '@/store/auth-store'

vi.mock('@/features/maintenance/OpenMaintenanceCard', () => ({
  OpenMaintenanceCard: () => <div>OPEN-MAINTENANCE</div>,
}))
vi.mock('@/features/inspections/InspectionsPage', () => ({
  InspectionComplianceWidget: () => <div>INSPECTION-ALERT</div>,
}))
vi.mock('@/features/auth/PhoneVerificationBanner', () => ({ PhoneVerificationBanner: () => null }))

const financial = {
  expected_rent: '114000',
  collected: '57000',
  collection_rate: 50,
  total_arrears: '79000',
  tenants_in_arrears: 2,
  occupancy_rate: 66.7,
  total_units: 6,
  occupied_units: 4,
  vacant_units: 2,
  total_properties: 1,
  monthly_chart: [],
  top_defaulters: [],
  recent_payments: [],
  aging: { current: '0', days_30: '0', days_60: '0', days_90_plus: '0' },
  attention: { vacant: 2, under_maintenance: 0, vacating: 0, leases_expiring: 0 },
}

const server = setupServer(
  http.get(`${API_BASE_URL}/dashboard/financial`, () => HttpResponse.json(financial)),
  http.get(`${API_BASE_URL}/dashboard/portfolio`, () =>
    HttpResponse.json({ stats: { total_properties: 1 } }),
  ),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useAuthStore.setState({
    user: {
      id: 'u1',
      organization_id: 'o1',
      full_name: 'Test Owner',
      email: 'owner@example.com',
      phone_number: '+254700000000',
      role: 'owner',
      is_active: true,
      is_email_verified: true,
      is_phone_verified: true,
      permissions: ['financials:view', 'maintenance:view'],
    },
  })
})

describe('DashboardPage', () => {
  it('puts the money first, ahead of maintenance and inspection notices', async () => {
    renderPage()

    const expected = await screen.findByText('Expected this month')
    const maintenance = screen.getByText('OPEN-MAINTENANCE')
    const inspections = screen.getByText('INSPECTION-ALERT')

    expect(expected.compareDocumentPosition(maintenance) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(expected.compareDocumentPosition(inspections) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the four figures two to a row on a phone', async () => {
    renderPage()

    const card = (await screen.findByText('Expected this month')).closest('div[class*="grid"]')
    expect(card).toHaveClass('grid-cols-2')
  })

  it('still shows maintenance for someone who cannot see the financials', async () => {
    useAuthStore.setState({
      user: { ...useAuthStore.getState().user!, permissions: ['maintenance:view'] },
    })

    renderPage()

    expect(await screen.findByText('OPEN-MAINTENANCE')).toBeInTheDocument()
  })
})

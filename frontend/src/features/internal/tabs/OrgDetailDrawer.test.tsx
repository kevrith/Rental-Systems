import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import type { OrgDetail } from '@/api/types'
import { API_BASE_URL } from '@/lib/api-client'

import { OrgDetailDrawer } from './OrgDetailDrawer'

const org = { id: 'o1', name: 'Acacia Rentals' } as OrgDetail

const server = setupServer(
  http.get(`${API_BASE_URL}/internal/organizations/o1/units`, () => HttpResponse.json([])),
  http.get(`${API_BASE_URL}/internal/organizations/o1/properties`, () => HttpResponse.json([])),
  http.get(`${API_BASE_URL}/internal/organizations/o1/addons`, () =>
    HttpResponse.json([
      {
        key: 'analytics',
        name: 'Advanced analytics',
        monthly: '800.00',
        included: false,
        active: false,
        started_on: null,
        added_by_name: null,
      },
    ]),
  ),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe('Organisation drawer', () => {
  it('has an Add-ons tab that opens the add-ons for that organisation', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <OrgDetailDrawer org={org} onClose={() => {}} />
      </QueryClientProvider>,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Add-ons' }))

    expect(await screen.findByText('Advanced analytics')).toBeInTheDocument()
    expect(screen.getByText('Monthly add-ons: KES 0.00')).toBeInTheDocument()
  })
})

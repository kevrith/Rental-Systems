import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import type { OrgAddon, OrgDetail } from '@/api/types'
import { API_BASE_URL } from '@/lib/api-client'
import { kes, shortDate } from '@/lib/format'

import { OrganizationAddons } from './OrganizationAddons'

const org = { id: 'o1', name: 'Acacia Rentals' } as OrgDetail
const base = `${API_BASE_URL}/internal/organizations/o1/addons`

function addon(changes: Partial<OrgAddon> & Pick<OrgAddon, 'key' | 'name' | 'monthly'>): OrgAddon {
  return { included: false, active: false, started_on: null, added_by_name: null, ...changes }
}

function catalogue(): OrgAddon[] {
  return [
    addon({ key: 'etims', name: 'eTIMS compliance module', monthly: '300.00', included: true }),
    addon({ key: 'analytics', name: 'Advanced analytics', monthly: '800.00' }),
    addon({ key: 'vacancy_portal', name: 'Vacancy marketing portal', monthly: '300.00' }),
    addon({ key: 'open_api', name: 'Open API access', monthly: '1000.00' }),
    addon({ key: 'extra_storage', name: 'Extra document storage (50GB)', monthly: '200.00' }),
  ]
}

let rows: OrgAddon[] = []
let calls: string[] = []
let refusal: string | null = null

function flip(key: string, active: boolean): OrgAddon[] {
  return rows.map((row) =>
    row.key === key
      ? { ...row, active, started_on: active ? '2026-12-10' : null, added_by_name: active ? 'Kelvin' : null }
      : row,
  )
}

const server = setupServer(
  http.get(base, () => HttpResponse.json(rows)),
  http.post(`${base}/:key/:action`, ({ params }) => {
    calls.push(`${params.action}:${params.key}`)
    if (refusal) return HttpResponse.json({ detail: refusal }, { status: 409 })
    rows = flip(String(params.key), params.action === 'start')
    return HttpResponse.json(rows)
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  server.resetHandlers()
  rows = catalogue()
  calls = []
  refusal = null
})
afterAll(() => server.close())

function renderTab() {
  rows = rows.length ? rows : catalogue()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <OrganizationAddons org={org} />
    </QueryClientProvider>,
  )
}

const rowFor = (name: string) => screen.getByText(name).closest('li') as HTMLElement

describe('Add-ons for one customer', () => {
  it('lists every add-on with its monthly price', async () => {
    rows = catalogue()
    renderTab()

    expect(await screen.findByText('Advanced analytics')).toBeInTheDocument()
    for (const row of catalogue()) {
      expect(within(rowFor(row.name)).getByText(`${kes(row.monthly)} a month`)).toBeInTheDocument()
    }
  })

  it('says an add-on that comes with the plan is included, with nothing to switch on', async () => {
    rows = catalogue()
    renderTab()

    await screen.findByText('eTIMS compliance module')
    const etims = rowFor('eTIMS compliance module')
    expect(within(etims).getByText(/included in this plan/i)).toBeInTheDocument()
    expect(within(etims).queryByRole('button')).toBeNull()
  })

  it('switches one on, and the list then shows when and by whom', async () => {
    rows = catalogue()
    const user = userEvent.setup()
    renderTab()

    await screen.findByText('Advanced analytics')
    await user.click(within(rowFor('Advanced analytics')).getByRole('button', { name: 'Switch on' }))

    const analytics = rowFor('Advanced analytics')
    expect(
      await within(analytics).findByText(`On since ${shortDate('2026-12-10')} by Kelvin`),
    ).toBeInTheDocument()
    expect(within(analytics).getByRole('button', { name: 'Switch off' })).toBeInTheDocument()
    expect(calls).toEqual(['start:analytics'])
  })

  it('switches one off again', async () => {
    rows = catalogue().map((row) =>
      row.key === 'extra_storage'
        ? { ...row, active: true, started_on: '2026-12-01', added_by_name: 'Kelvin' }
        : row,
    )
    const user = userEvent.setup()
    renderTab()

    await screen.findByText('Extra document storage (50GB)')
    await user.click(
      within(rowFor('Extra document storage (50GB)')).getByRole('button', { name: 'Switch off' }),
    )

    expect(
      await within(rowFor('Extra document storage (50GB)')).findByRole('button', { name: 'Switch on' }),
    ).toBeInTheDocument()
    expect(calls).toEqual(['end:extra_storage'])
  })

  it('totals what the active add-ons cost each month, leaving out included ones', async () => {
    rows = catalogue().map((row) =>
      ['etims', 'analytics', 'vacancy_portal'].includes(row.key)
        ? { ...row, active: true, started_on: '2026-12-01', added_by_name: 'Kelvin' }
        : row,
    )
    renderTab()

    // etims is active but included in the plan, so only 800 + 300 count.
    expect(await screen.findByText(`Monthly add-ons: ${kes('1100.00')}`)).toBeInTheDocument()
  })

  it('says what switching on does and does not do', async () => {
    rows = catalogue()
    renderTab()

    expect(
      await screen.findByText('Billed from the next renewal. The customer is told the new amount first.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Features are not locked; this records and bills only.')).toBeInTheDocument()
  })

  it('shows the reason when the server refuses', async () => {
    rows = catalogue()
    refusal = 'Already switched on'
    const user = userEvent.setup()
    renderTab()

    await screen.findByText('Advanced analytics')
    await user.click(within(rowFor('Advanced analytics')).getByRole('button', { name: 'Switch on' }))

    expect(await screen.findByText('Already switched on')).toBeInTheDocument()
  })
})

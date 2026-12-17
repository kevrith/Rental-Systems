import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import { UnitSetupPage } from '@/features/units/UnitSetupPage'
import { API_BASE_URL } from '@/lib/api-client'

let sent: unknown
let existing: { unit_number: string }[] = []
let failWith: { status: number; detail: string } | null = null

const server = setupServer(
  http.get(`${API_BASE_URL}/properties`, () =>
    HttpResponse.json([{ id: 'p1', name: 'Kilimani Heights' }]),
  ),
  http.get(`${API_BASE_URL}/properties/p1/units`, () => HttpResponse.json(existing)),
  http.post(`${API_BASE_URL}/units/bulk-mixed`, async ({ request }) => {
    sent = await request.json()
    if (failWith) return HttpResponse.json({ detail: failWith.detail }, { status: failWith.status })
    const units = (sent as { units: unknown[] }).units
    return HttpResponse.json({ created: units.length, units }, { status: 201 })
  }),
  http.patch(`${API_BASE_URL}/customer-success/onboarding`, () => HttpResponse.json({})),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  server.resetHandlers()
  sent = undefined
  existing = []
  failWith = null
})
afterAll(() => server.close())

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/units/setup?property_id=p1']}>
        <Routes>
          <Route path="/units/setup" element={<UnitSetupPage />} />
          <Route path="/properties/:id" element={<p>Property page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

async function addNames(user: ReturnType<typeof userEvent.setup>, prefix: string, count: number) {
  await screen.findByRole('option', { name: 'Kilimani Heights' })
  const prefixField = screen.getByLabelText('Prefix')
  await user.clear(prefixField)
  await user.type(prefixField, prefix)
  const countField = screen.getByLabelText('How many names')
  await user.clear(countField)
  await user.type(countField, String(count))
  await user.click(screen.getByRole('button', { name: 'Add names' }))
}

describe('set up units', () => {
  it('adds one row for each generated name', async () => {
    const user = userEvent.setup()
    renderPage()

    await addNames(user, 'A', 3)

    expect(screen.getByLabelText('Name of row 1')).toHaveValue('A01')
    expect(screen.getByLabelText('Name of row 2')).toHaveValue('A02')
    expect(screen.getByLabelText('Name of row 3')).toHaveValue('A03')
  })

  it('fills type and rent on the rows in a range only', async () => {
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 4)

    await user.type(screen.getByLabelText('From name'), 'A01')
    await user.type(screen.getByLabelText('To name'), 'A02')
    await user.type(screen.getByLabelText('Type'), 'Bedsitter')
    await user.type(screen.getByLabelText('Monthly rent (KES)'), '8000')
    await user.click(screen.getByRole('button', { name: 'Apply to rows' }))

    expect(screen.getByLabelText('Type of row 1')).toHaveValue('Bedsitter')
    expect(screen.getByLabelText('Rent of row 2')).toHaveValue(8000)
    expect(screen.getByLabelText('Type of row 3')).toHaveValue('')
    expect(screen.getByLabelText('Rent of row 4')).toHaveValue(null)
  })

  it('says so when a range matches nothing, and changes nothing', async () => {
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 2)

    await user.type(screen.getByLabelText('From name'), 'A02')
    await user.type(screen.getByLabelText('To name'), 'A01')
    await user.type(screen.getByLabelText('Monthly rent (KES)'), '5000')
    await user.click(screen.getByRole('button', { name: 'Apply to rows' }))

    expect(screen.getByText('No rows match that range')).toBeInTheDocument()
    expect(screen.getByLabelText('Rent of row 1')).toHaveValue(null)
  })

  it('keeps Create disabled until every row is valid, and marks the problem rows', async () => {
    existing = [{ unit_number: 'A02' }]
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 3)

    const create = screen.getByRole('button', { name: 'Create 3 units' })
    expect(create).toBeDisabled()
    expect(await screen.findByText('Already used on this property')).toBeInTheDocument()

    await user.clear(screen.getByLabelText('Name of row 2'))
    await user.type(screen.getByLabelText('Name of row 2'), 'A01')
    expect(screen.getAllByText('Repeated in this list')).toHaveLength(2)

    await user.clear(screen.getByLabelText('Name of row 2'))
    await user.type(screen.getByLabelText('Name of row 2'), 'A04')
    for (const row of [1, 2, 3]) {
      await user.type(screen.getByLabelText(`Rent of row ${row}`), '9000')
    }
    expect(screen.getByRole('button', { name: 'Create 3 units' })).toBeEnabled()
  })

  it('sends every row in order in one request, then opens the property', async () => {
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 2)

    await user.type(screen.getByLabelText('Type of row 1'), 'Bedsitter')
    await user.type(screen.getByLabelText('Rent of row 1'), '8000')
    await user.type(screen.getByLabelText('Rent of row 2'), '14000')
    await user.type(screen.getByLabelText('Bedrooms of row 2'), '1')
    await user.click(screen.getByRole('button', { name: 'Create 2 units' }))

    expect(await screen.findByText('Property page')).toBeInTheDocument()
    expect(sent).toEqual({
      property_id: 'p1',
      units: [
        {
          unit_number: 'A01',
          unit_type: 'Bedsitter',
          bedrooms: null,
          bathrooms: null,
          monthly_rent: '8000',
          deposit_amount: '0',
        },
        {
          unit_number: 'A02',
          unit_type: null,
          bedrooms: 1,
          bathrooms: null,
          monthly_rent: '14000',
          deposit_amount: '0',
        },
      ],
    })
  })

  it('shows the server message and keeps the rows when a name clashes', async () => {
    failWith = { status: 409, detail: 'These unit numbers already exist: A01' }
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 1)
    await user.type(screen.getByLabelText('Rent of row 1'), '8000')

    await user.click(screen.getByRole('button', { name: 'Create 1 unit' }))

    expect(await screen.findByText('These unit numbers already exist: A01')).toBeInTheDocument()
    expect(screen.getByLabelText('Name of row 1')).toHaveValue('A01')
  })

  it('marks a row with no rent and says how many rows need attention', async () => {
    const user = userEvent.setup()
    renderPage()
    await addNames(user, 'A', 3)

    expect(screen.getByText('3 rows need attention')).toBeInTheDocument()
    expect(screen.getByLabelText('Rent of row 1')).toHaveAttribute('aria-invalid', 'true')

    await user.type(screen.getByLabelText('Rent of row 1'), '8000')
    expect(screen.getByText('2 rows need attention')).toBeInTheDocument()
    expect(screen.getByLabelText('Rent of row 1')).not.toHaveAttribute('aria-invalid')
  })

  it('starts letter names at A, not at the number-style prefix', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('option', { name: 'Kilimani Heights' })

    await user.selectOptions(screen.getByLabelText('Naming style'), 'letters')

    expect(screen.getByLabelText('Prefix')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Add names' }))
    expect(screen.getByLabelText('Name of row 1')).toHaveValue('A')
    expect(screen.getByLabelText('Name of row 2')).toHaveValue('B')
  })
})

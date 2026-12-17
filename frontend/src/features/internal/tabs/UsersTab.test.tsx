import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { ViewAsBanner } from '@/components/ViewAsBanner'
import { UsersTab } from '@/features/internal/tabs/UsersTab'
import { API_BASE_URL } from '@/lib/api-client'
import { VIEW_AS_KEY } from '@/lib/view-as'

const base = {
  email: 'jane@example.com',
  phone_number: '+254712345678',
  is_active: true,
  is_platform_staff: false,
  last_login_at: null,
  created_at: '2026-01-01T00:00:00Z',
  organization_id: 'o1',
  organization_name: 'Acacia Rentals',
}
const users = [
  { ...base, id: 'u1', full_name: 'Jane Wanjiru', role: 'owner' },
  { ...base, id: 'u2', full_name: 'Staff Person', role: 'system_admin', is_platform_staff: true },
  { ...base, id: 'u3', full_name: 'Gone Person', role: 'owner', is_active: false },
]

let sent: unknown
const server = setupServer(
  http.get(`${API_BASE_URL}/internal/users`, () => HttpResponse.json(users)),
  http.post(`${API_BASE_URL}/internal/users/u1/impersonate`, async ({ request }) => {
    sent = await request.json()
    return HttpResponse.json({
      access_token: 'view-token',
      expires_in: 1800,
      organization_name: 'Acacia Rentals',
      target_user: { ...users[0] },
    })
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => {
  vi.unstubAllGlobals()
  sessionStorage.clear()
})
afterAll(() => server.close())

describe('viewing as a customer from the users screen', () => {
  it('offers it only for active customers, and asks why first', async () => {
    const user = userEvent.setup()
    const assign = vi.fn()
    vi.stubGlobal('location', { href: 'http://localhost/', origin: 'http://localhost', assign })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <UsersTab />
      </QueryClientProvider>,
    )

    const buttons = await screen.findAllByTitle('View as this user')
    expect(buttons).toHaveLength(1)
    await user.click(buttons[0])

    const confirm = screen.getByRole('button', { name: 'View as customer' })
    expect(confirm).toBeDisabled()
    await user.type(screen.getByLabelText(/reason/i), 'Support call about arrears')
    await user.click(confirm)

    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('/dashboard'))
    expect(sent).toEqual({ reason: 'Support call about arrears' })
  })
})

describe('the banner', () => {
  it('says who is being viewed and lets staff leave', async () => {
    const user = userEvent.setup()
    const replace = vi.fn()
    vi.stubGlobal('location', { href: 'http://localhost/', origin: 'http://localhost', replace })
    sessionStorage.setItem(
      VIEW_AS_KEY,
      JSON.stringify({ userName: 'Jane Wanjiru', organizationName: 'Acacia Rentals' }),
    )
    render(<ViewAsBanner />)

    expect(screen.getByText('Viewing Jane Wanjiru at Acacia Rentals. Read only.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Exit' }))

    expect(replace).toHaveBeenCalledWith('/internal/users')
  })

  it('shows nothing outside a view', () => {
    const { container } = render(<ViewAsBanner />)

    expect(container).toBeEmptyDOMElement()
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

  it('shows each person as a card with every action named', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <UsersTab />
      </QueryClientProvider>,
    )

    const card = (await screen.findByText('Jane Wanjiru')).closest('li') as HTMLElement
    expect(screen.queryByRole('table')).toBeNull()
    expect(within(card).getByRole('button', { name: 'Reset pwd' })).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Sign out everywhere' })).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'View as' })).toBeInTheDocument()
  })
})

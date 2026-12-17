import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest'

import { PhoneCodeEntry } from '@/features/settings/PhoneCodeEntry'
import { API_BASE_URL } from '@/lib/api-client'
import { useAuthStore, type AuthUser } from '@/store/auth-store'

const owner: AuthUser = {
  id: 'u1',
  organization_id: 'o1',
  full_name: 'Jane Wanjiru',
  email: 'jane@example.com',
  phone_number: '+254712345678',
  role: 'owner',
  is_active: true,
  is_email_verified: true,
  is_phone_verified: false,
  permissions: [],
}

let delivery: 'manual' | 'sms' = 'manual'
let sent: unknown
const server = setupServer(
  http.get(`${API_BASE_URL}/auth/config`, () => HttpResponse.json({ otp_delivery: delivery })),
  http.post(`${API_BASE_URL}/auth/verify-phone`, async ({ request }) => {
    const body = (await request.json()) as { otp_code: string }
    sent = body
    if (body.otp_code !== '123456') {
      return HttpResponse.json({ detail: 'Invalid or expired code' }, { status: 400 })
    }
    return HttpResponse.json({ ...owner, is_phone_verified: true })
  }),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
beforeEach(() => {
  delivery = 'manual'
  useAuthStore.getState().logout()
  useAuthStore.getState().setSession({ accessToken: 'a', refreshToken: 'r', user: owner })
})
afterEach(() => {
  server.resetHandlers()
  sent = undefined
})
afterAll(() => server.close())

function renderEntry() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <PhoneCodeEntry />
    </QueryClientProvider>,
  )
}

describe('entering the code RentFlow sent to confirm a phone', () => {
  it('verifies the phone with the code and shows the number as verified', async () => {
    const user = userEvent.setup()
    renderEntry()

    await user.type(await screen.findByLabelText(/verification code/i), '123456')
    await user.click(screen.getByRole('button', { name: 'Verify phone' }))

    await expect.poll(() => useAuthStore.getState().user?.is_phone_verified).toBe(true)
    expect(sent).toEqual({ otp_code: '123456' })
  })

  it('shows the refusal for a wrong code and leaves the phone unverified', async () => {
    const user = userEvent.setup()
    renderEntry()

    await user.type(await screen.findByLabelText(/verification code/i), '999999')
    await user.click(screen.getByRole('button', { name: 'Verify phone' }))

    expect(await screen.findByText('Invalid or expired code')).toBeInTheDocument()
    expect(useAuthStore.getState().user?.is_phone_verified).toBe(false)
  })

  it('does not ask for a code that is not a number', async () => {
    const user = userEvent.setup()
    renderEntry()

    await user.type(await screen.findByLabelText(/verification code/i), 'abc')
    await user.click(screen.getByRole('button', { name: 'Verify phone' }))

    expect(await screen.findByText(/enter the code/i)).toBeInTheDocument()
    expect(sent).toBeUndefined()
  })

  it('shows nothing once the phone is verified', async () => {
    useAuthStore.getState().setSession({
      accessToken: 'a',
      refreshToken: 'r',
      user: { ...owner, is_phone_verified: true },
    })
    renderEntry()

    expect(screen.queryByLabelText(/verification code/i)).toBeNull()
  })

  it('shows nothing when codes are texted, because the banner handles that', async () => {
    delivery = 'sms'
    renderEntry()

    // Wait for the config to load, then check nothing appeared.
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByLabelText(/verification code/i)).toBeNull()
  })
})

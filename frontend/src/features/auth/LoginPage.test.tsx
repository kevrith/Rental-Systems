import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { LoginPage } from '@/features/auth/LoginPage'
import { API_BASE_URL } from '@/lib/api-client'

const server = setupServer(
  http.get(`${API_BASE_URL}/auth/config`, () => HttpResponse.json({ otp_delivery: 'manual' })),
  http.post(`${API_BASE_URL}/auth/login`, () =>
    HttpResponse.json({
      otp_required: true,
      challenge_token: 'challenge',
      expires_in: 300,
      message: 'Use your passkey to finish signing in.',
      tokens: null,
      delivery: 'passkey',
      webauthn_options: JSON.stringify({ challenge: 'YWJj', allowCredentials: [] }),
    }),
  ),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => vi.unstubAllGlobals())
afterAll(() => server.close())

async function signInWithPassword() {
  const user = userEvent.setup()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  await user.type(screen.getByLabelText('Email'), 'staff@example.com')
  await user.type(screen.getByLabelText('Password'), 'not-a-real-password')
  await user.click(screen.getByRole('button', { name: 'Log in' }))
  await screen.findByRole('heading', { name: 'Use your passkey' })
  return user
}

describe('a sign-in that only a passkey can finish', () => {
  it('offers the passkey and no code field or resend', async () => {
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})

    await signInWithPassword()

    expect(screen.getByRole('button', { name: 'Use your passkey' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Verification code')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /resend/i })).not.toBeInTheDocument()
  })

  it('says what to do when the browser cannot use passkeys', async () => {
    await signInWithPassword()

    expect(
      screen.getByText(
        'This browser cannot use passkeys. Open RentFlow on its main address in an up-to-date browser.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Use your passkey' })).not.toBeInTheDocument()
  })

  it('says what to do when the web address cannot use passkeys', async () => {
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
    vi.stubGlobal('navigator', {
      ...navigator,
      userAgent: navigator.userAgent,
      credentials: {
        get: () => Promise.reject(new DOMException('The relying party ID is not valid', 'SecurityError')),
      },
    })
    const user = await signInWithPassword()

    await user.click(screen.getByRole('button', { name: 'Use your passkey' }))

    expect(
      await screen.findByText(
        'Passkeys do not work on this web address. Open RentFlow on its main address and try again.',
      ),
    ).toBeInTheDocument()
  })
})

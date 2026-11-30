import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { PasskeySetupPage } from '@/features/internal/PasskeySetupPage'
import { API_BASE_URL } from '@/lib/api-client'

const server = setupServer(
  http.get(`${API_BASE_URL}/auth/webauthn/credentials`, () => HttpResponse.json([])),
  http.post(`${API_BASE_URL}/auth/webauthn/register/options`, () =>
    HttpResponse.json({ detail: 'Sign in with your passkey to use the admin area' }, { status: 403 }),
  ),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => vi.unstubAllGlobals())
afterAll(() => server.close())

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PasskeySetupPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('PasskeySetupPage', () => {
  it('asks for a passkey, with a way out and no admin menus', () => {
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})

    renderPage()

    expect(screen.getByRole('heading', { name: 'Register a passkey' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument()
  })

  it('says what to do when the browser cannot use passkeys', () => {
    renderPage()

    expect(
      screen.getByText(
        'This browser cannot use passkeys. Open RentFlow on its main address in an up-to-date browser.',
      ),
    ).toBeInTheDocument()
  })

  it("shows the server's reason when registering fails", async () => {
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Add a passkey' }))

    expect(await screen.findByText('Sign in with your passkey to use the admin area')).toBeInTheDocument()
  })
})

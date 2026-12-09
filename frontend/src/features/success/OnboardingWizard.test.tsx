import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest'

import type { OnboardingProgress } from '@/api/types'
import { OnboardingWizard } from '@/features/success/OnboardingWizard'
import { API_BASE_URL } from '@/lib/api-client'
import { useAuthStore } from '@/store/auth-store'

const FRESH: OnboardingProgress = {
  added_property: false,
  added_units: false,
  invited_caretaker: false,
  added_tenant: false,
  setup_payment: false,
  dismissed_at: null,
  completed_at: null,
}

let progress: OnboardingProgress = FRESH
let requests = 0

const server = setupServer(
  http.get(`${API_BASE_URL}/customer-success/onboarding`, () => {
    requests += 1
    return HttpResponse.json(progress)
  }),
  http.post(`${API_BASE_URL}/customer-success/onboarding/dismiss`, () =>
    HttpResponse.json({ ...progress, dismissed_at: '2026-12-09T10:00:00Z' }),
  ),
)
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

function signIn(userId: string) {
  useAuthStore.setState({
    user: {
      id: userId,
      organization_id: 'org-1',
      full_name: 'Test Owner',
      email: 'owner@example.com',
      phone_number: '+254700000000',
      role: 'owner',
      is_active: true,
      is_email_verified: true,
      is_phone_verified: true,
      permissions: ['onboarding:manage'],
    },
  })
}

/** A page load: a new component tree with a new query cache, as after a reload. */
function loadPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <OnboardingWizard />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  localStorage.clear()
  progress = FRESH
  requests = 0
  signIn('user-1')
})

describe('OnboardingWizard', () => {
  it('opens by itself the first time this person signs in on this browser', async () => {
    loadPage()

    expect(await screen.findByRole('dialog', { name: 'Get started with RentFlow' })).toBeInTheDocument()
  })

  it('stays closed on later page loads, leaving only the setup guide button', async () => {
    const first = loadPage()
    await screen.findByRole('dialog')
    await userEvent.click(screen.getByRole('button', { name: 'Not now' }))
    first.unmount()

    loadPage()

    expect(await screen.findByRole('button', { name: /Setup guide/ })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('stays closed after a reload even if it was never closed by hand', async () => {
    const first = loadPage()
    await screen.findByRole('dialog')
    first.unmount()

    loadPage()

    expect(await screen.findByRole('button', { name: /Setup guide/ })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens again from the setup guide button', async () => {
    const first = loadPage()
    await screen.findByRole('dialog')
    first.unmount()
    loadPage()

    await userEvent.click(await screen.findByRole('button', { name: /Setup guide/ }))

    expect(screen.getByRole('dialog', { name: 'Get started with RentFlow' })).toBeInTheDocument()
  })

  it('still opens by itself for a different person on the same browser', async () => {
    const first = loadPage()
    await screen.findByRole('dialog')
    first.unmount()
    signIn('user-2')

    loadPage()

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('shows nothing once it has been dismissed for good', async () => {
    progress = { ...FRESH, dismissed_at: '2026-12-01T08:00:00Z' }

    loadPage()
    await waitFor(() => expect(requests).toBeGreaterThan(0))
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Setup guide/ })).not.toBeInTheDocument()
  })
})

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest'

import { AdminShell } from '@/components/layout/AdminShell'
import { API_BASE_URL } from '@/lib/api-client'
import { useAuthStore } from '@/store/auth-store'

const server = setupServer(http.get(`${API_BASE_URL}/*`, () => HttpResponse.json({ unread: 0 })))
beforeAll(() => server.listen())
afterAll(() => server.close())

beforeEach(() => {
  useAuthStore.getState().setSession({
    accessToken: `h.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.s`,
    refreshToken: 'r',
    user: {
      id: 's1',
      organization_id: 'o0',
      full_name: 'Staff Person',
      email: 'staff@example.com',
      phone_number: '+254700000000',
      role: 'system_admin',
      is_active: true,
      is_email_verified: true,
      is_phone_verified: true,
      is_platform_staff: true,
    },
  })
})

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/internal']}>
        <Routes>
          <Route element={<AdminShell />}>
            <Route path="/internal" element={<div>Overview screen</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('AdminShell', () => {
  it('has one sidebar listing the admin sections and no landlord menus', () => {
    renderShell()

    expect(screen.getAllByRole('navigation')).toHaveLength(1)
    for (const label of [
      'Overview',
      'Organisations',
      'Users',
      'Customer health',
      'Content',
      'Broadcast',
      'Breach register',
      'Audit log',
      'Task runner',
      'My account',
    ]) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
    }
    expect(screen.queryByRole('link', { name: /tenants|payments|properties/i })).toBeNull()
  })

  it('names the area, warns that changes are audited and shows the screen', () => {
    renderShell()

    expect(screen.getByText('RentFlow - Platform administration')).toBeInTheDocument()
    expect(screen.getByText('Staff only. Changes are audited')).toBeInTheDocument()
    expect(screen.getByText('Overview screen')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Notifications' })).toHaveAttribute(
      'href',
      '/internal/notifications',
    )
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })
})

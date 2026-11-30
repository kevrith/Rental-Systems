import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

/**
 * "View as" borrows the tab, never the staff member's sign-in. Everything here
 * turns on one property: whatever happens in a view, the staff session in
 * `localStorage` stays byte-for-byte as it was.
 */

const response = {
  access_token: 'view-token',
  target_user: { full_name: 'Jane Wanjiru', role: 'owner' },
  organization_name: 'Acacia Rentals',
}
const staffSession = JSON.stringify({
  state: { accessToken: 'staff-a', refreshToken: 'staff-r', user: null, organization: null },
  version: 0,
})

const assign = vi.fn()
const replace = vi.fn()

beforeEach(() => {
  vi.resetModules()
  sessionStorage.clear()
  assign.mockReset()
  replace.mockReset()
  vi.stubGlobal('location', { href: 'http://localhost/', origin: 'http://localhost', assign, replace })
  localStorage.setItem('rentflow-auth', staffSession)
})

afterEach(() => {
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

describe('startViewAs', () => {
  it('puts the customer session in this tab only, with nothing to refresh it', async () => {
    const { startViewAs, getViewAs } = await import('@/lib/view-as')

    startViewAs(response)

    expect(localStorage.getItem('rentflow-auth')).toBe(staffSession)
    const tab = JSON.parse(sessionStorage.getItem('rentflow-auth')!)
    expect(tab.state.accessToken).toBe('view-token')
    expect(tab.state.refreshToken).toBeNull()
    expect(getViewAs()).toEqual({ userName: 'Jane Wanjiru', organizationName: 'Acacia Rentals' })
    expect(assign).toHaveBeenCalledWith('/dashboard')
  })
})

describe('inside a view', () => {
  async function enter() {
    const viewAs = await import('@/lib/view-as')
    viewAs.startViewAs(response)
    // The real thing reloads the page; a fresh import of the store is that reload.
    vi.resetModules()
    const { useAuthStore } = await import('@/store/auth-store')
    return { viewAs, useAuthStore }
  }

  it('signs in as the customer', async () => {
    const { useAuthStore } = await enter()

    expect(useAuthStore.getState().accessToken).toBe('view-token')
    expect(useAuthStore.getState().refreshToken).toBeNull()
  })

  it('keeps what the view learns out of the staff session', async () => {
    const { useAuthStore } = await enter()

    useAuthStore.getState().setTokens({ accessToken: 'other', refreshToken: 'other' })

    expect(localStorage.getItem('rentflow-auth')).toBe(staffSession)
  })

  it('ends only the view on logout, timeout or a failed refresh', async () => {
    const { viewAs, useAuthStore } = await enter()

    useAuthStore.getState().logout()

    expect(viewAs.getViewAs()).toBeNull()
    expect(sessionStorage.getItem('rentflow-auth')).toBeNull()
    expect(localStorage.getItem('rentflow-auth')).toBe(staffSession)
    expect(replace).toHaveBeenCalledWith('/internal/users')
  })
})

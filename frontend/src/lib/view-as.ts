/**
 * "View as": platform staff looking at a customer's account, read-only.
 *
 * The customer session lives in this tab's `sessionStorage`, and the page is
 * reloaded on the way in and on the way out. `auth-store` binds its storage when
 * it loads, so every screen works unchanged, cached data is dropped with the
 * page, and the staff member's own session in `localStorage` is never written.
 * The server enforces read-only; nothing here is a security control.
 */

export const VIEW_AS_KEY = 'rentflow-view-as'

/** The same name `auth-store` persists under. */
const AUTH_KEY = 'rentflow-auth'

export interface ViewAs {
  userName: string
  organizationName: string
}

export function getViewAs(): ViewAs | null {
  try {
    const raw = sessionStorage.getItem(VIEW_AS_KEY)
    return raw ? (JSON.parse(raw) as ViewAs) : null
  } catch {
    return null
  }
}

export function startViewAs(response: {
  access_token: string
  target_user: { full_name: string }
  organization_name: string
}): void {
  const state = {
    accessToken: response.access_token,
    // Nothing to refresh with: when the token ends, so does the view.
    refreshToken: null,
    user: null,
    organization: null,
  }
  sessionStorage.setItem(AUTH_KEY, JSON.stringify({ state, version: 0 }))
  sessionStorage.setItem(
    VIEW_AS_KEY,
    JSON.stringify({
      userName: response.target_user.full_name,
      organizationName: response.organization_name,
    } satisfies ViewAs),
  )
  window.location.assign('/dashboard')
}

export function endViewAs(): void {
  sessionStorage.removeItem(VIEW_AS_KEY)
  sessionStorage.removeItem(AUTH_KEY)
  window.location.replace('/internal/users')
}

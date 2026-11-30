import { useQuery, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { authApi } from '@/api/auth'
import { PageLoader } from '@/components/ui'
import { API_BASE_URL, isTokenExpired } from '@/lib/api-client'
import { queryKeys } from '@/lib/query-client'
import { useAuthStore } from '@/store/auth-store'

/** Where a staff account without a passkey is held. */
const PASSKEY_SETUP_PATH = '/internal/passkey-setup'

/**
 * Gate for every authenticated route.
 *
 * Holding a token is not the same as knowing who you are: the profile carries
 * the permission list that drives navigation and per-page guards, so it is
 * fetched before anything renders.
 */
export function ProtectedRoute({
  requirePermission,
  allowRoles,
  requirePlatformStaff = false,
  redirectTo = '/login',
}: {
  requirePermission?: string
  allowRoles?: string[]
  /** RentFlow's own team, not a tenant role — see `app.api.deps.require_platform_staff`. */
  requirePlatformStaff?: boolean
  redirectTo?: string
}) {
  const location = useLocation()
  const accessToken = useAuthStore((state) => state.accessToken)
  const refreshToken = useAuthStore((state) => state.refreshToken)
  const setTokens = useAuthStore((state) => state.setTokens)
  const logout = useAuthStore((state) => state.logout)
  const user = useAuthStore((state) => state.user)
  const setUser = useAuthStore((state) => state.setUser)

  // Proactively refresh before firing /auth/me when the access token is already
  // expired. This avoids the 401 → refresh → retry round-trip on return after
  // a long absence, which is especially slow on a cold Render instance.
  const [ready, setReady] = useState(false)
  useEffect(() => {
    if (!accessToken) { setReady(true); return }
    if (!isTokenExpired(accessToken)) { setReady(true); return }
    if (!refreshToken) { logout(); setReady(true); return }

    axios
      .post<{ access_token: string; refresh_token: string }>(
        `${API_BASE_URL}/auth/refresh`,
        { refresh_token: refreshToken },
      )
      .then(({ data }) => {
        setTokens({ accessToken: data.access_token, refreshToken: data.refresh_token })
      })
      .catch(() => logout())
      .finally(() => setReady(true))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const profile = useQuery({
    queryKey: queryKeys.me,
    queryFn: authApi.me,
    enabled: ready && Boolean(accessToken),
    staleTime: 5 * 60_000,
  })

  useEffect(() => {
    if (profile.data) setUser(profile.data)
  }, [profile.data, setUser])

  // A staff session that never used the passkey can only be replaced. Only the
  // server's answer decides this; a remembered one may be out of date.
  const queryClient = useQueryClient()
  const mustSignInAgain = requirePlatformStaff && profile.data?.admin_access === 'sign_in_again'

  // Declared after the query on purpose: clearing the profile any earlier in the
  // same commit lets the query's own effect fetch it straight back.
  useEffect(() => {
    if (!mustSignInAgain) return
    queryClient.removeQueries({ queryKey: queryKeys.me })
    logout()
  }, [mustSignInAgain, queryClient, logout])

  if (!ready) return <PageLoader />

  if (!accessToken) {
    return <Navigate to={redirectTo} replace state={{ from: location.pathname }} />
  }

  // No cached profile and none loaded yet — wait rather than flashing a denial.
  if (!user && profile.isPending) {
    return <PageLoader />
  }

  if (profile.isError && !user) {
    return <Navigate to={redirectTo} replace />
  }

  const current = profile.data ?? user

  // Staff have their own area. Every route with `allowRoles` belongs to a
  // customer or a tenant, so none of them is theirs.
  if (allowRoles && current?.is_platform_staff) {
    return <Navigate to="/internal" replace />
  }

  if (allowRoles && current && !allowRoles.includes(current.role)) {
    // Tenants get their own shell; staff should never land in it, and vice versa.
    return <Navigate to={current.role === 'tenant' ? '/portal' : '/dashboard'} replace />
  }

  if (requirePermission && current && !current.permissions?.includes(requirePermission)) {
    return <Navigate to="/dashboard" replace />
  }

  if (requirePlatformStaff && current && !current.is_platform_staff) {
    return <Navigate to="/dashboard" replace />
  }

  if (mustSignInAgain) return <PageLoader />

  if (
    requirePlatformStaff &&
    current?.admin_access === 'setup_passkey' &&
    location.pathname !== PASSKEY_SETUP_PATH
  ) {
    return <Navigate to={PASSKEY_SETUP_PATH} replace />
  }

  return <Outlet />
}

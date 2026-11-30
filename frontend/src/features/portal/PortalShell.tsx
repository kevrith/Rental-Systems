import { useQuery } from '@tanstack/react-query'
import { CreditCard, FileText, Home, LogOut, PenLine, Settings, Wrench } from 'lucide-react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'

import { portalApi } from '@/api'
import { authApi } from '@/api/auth'
import { InstallPrompt } from '@/components/InstallPrompt'
import { ViewAsBanner } from '@/components/ViewAsBanner'
import { AppHeader } from '@/components/ui/layout'
import { useInactivityLogout } from '@/hooks/use-inactivity-logout'
import { cn } from '@/lib/cn'
import { queryKeys } from '@/lib/query-client'
import { getViewAs } from '@/lib/view-as'
import { useAuthStore } from '@/store/auth-store'

const TABS = [
  { to: '/portal', label: 'Home', icon: <Home className="h-5 w-5" />, end: true },
  { to: '/portal/payments', label: 'Payments', icon: <CreditCard className="h-5 w-5" /> },
  { to: '/portal/documents', label: 'Documents', icon: <FileText className="h-5 w-5" /> },
  { to: '/portal/maintenance', label: 'Requests', icon: <Wrench className="h-5 w-5" /> },
  { to: '/portal/signature', label: 'Signature', icon: <PenLine className="h-5 w-5" /> },
]

/**
 * The tenant portal shell (US-029).
 *
 * Phone-first with a bottom tab bar: a tenant opens this to do one of four
 * things, and every one of them is a thumb's reach away.
 */
export function PortalShell() {
  const navigate = useNavigate()
  const user = useAuthStore((state) => state.user)

  useInactivityLogout()

  // Only for the organisation's name; the header still renders without it.
  const home = useQuery({ queryKey: queryKeys.portalHome, queryFn: portalApi.home })
  const firstName = user?.full_name?.trim().split(/\s+/)[0]

  const logout = async () => {
    try {
      await authApi.logout(useAuthStore.getState().refreshToken)
    } catch {
      // The local session ends either way.
    }
    useAuthStore.getState().logout()
    navigate('/login', { replace: true })
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <ViewAsBanner />
      <AppHeader
        title={home.data?.organization_name ?? 'Tenant portal'}
        subtitle={firstName ? `Hello, ${firstName}` : undefined}
        actions={
          <>
            <Link
              to="/portal/privacy"
              aria-label="Privacy settings"
              className="flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-700"
            >
              <Settings className="h-5 w-5" />
            </Link>
            <button
              type="button"
              onClick={logout}
              aria-label="Log out"
              className="flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-danger-600"
            >
              <LogOut className="h-5 w-5" />
            </button>
          </>
        }
      />

      <main className="mx-auto w-full min-w-0 max-w-lg flex-1 px-4 py-5 pb-24">
        <Outlet />
      </main>

      {!getViewAs() && <InstallPrompt />}

      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200 bg-white pb-safe">
        <ul className="mx-auto flex max-w-lg">
          {TABS.map((tab) => (
            <li key={tab.to} className="flex-1">
              <NavLink
                to={tab.to}
                end={tab.end}
                data-touch-target
                className={({ isActive }) =>
                  cn(
                    'flex flex-col items-center gap-0.5 py-2.5 text-[11px] font-medium transition-colors',
                    isActive ? 'text-brand-700' : 'text-slate-500 hover:text-slate-700',
                  )
                }
              >
                {tab.icon}
                {tab.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  )
}

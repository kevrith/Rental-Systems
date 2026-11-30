import { useQuery } from '@tanstack/react-query'
import {
  AlertOctagon,
  Bell,
  Building2,
  FileEdit,
  HeartPulse,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Menu,
  ScrollText,
  ShieldAlert,
  Terminal,
  UserRound,
  Users,
  X,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'

import { notificationsApi } from '@/api'
import { authApi } from '@/api/auth'
import { useInactivityLogout } from '@/hooks/use-inactivity-logout'
import { isTokenExpired } from '@/lib/api-client'
import { cn } from '@/lib/cn'
import { queryKeys } from '@/lib/query-client'
import { useAuthStore } from '@/store/auth-store'

/** One list, so a new admin section is one line here and one route in `App`. */
const ADMIN_NAV: { to: string; label: string; icon: ReactNode; end?: boolean }[] = [
  { to: '/internal', label: 'Overview', icon: <LayoutDashboard className="h-4 w-4" />, end: true },
  { to: '/internal/organizations', label: 'Organisations', icon: <Building2 className="h-4 w-4" /> },
  { to: '/internal/users', label: 'Users', icon: <Users className="h-4 w-4" /> },
  { to: '/internal/health', label: 'Customer health', icon: <HeartPulse className="h-4 w-4" /> },
  { to: '/internal/content', label: 'Content', icon: <FileEdit className="h-4 w-4" /> },
  { to: '/internal/broadcast', label: 'Broadcast', icon: <Megaphone className="h-4 w-4" /> },
  { to: '/internal/breaches', label: 'Breach register', icon: <AlertOctagon className="h-4 w-4" /> },
  { to: '/internal/audit', label: 'Audit log', icon: <ScrollText className="h-4 w-4" /> },
  { to: '/internal/tasks', label: 'Task runner', icon: <Terminal className="h-4 w-4" /> },
  { to: '/internal/account', label: 'My account', icon: <UserRound className="h-4 w-4" /> },
]

/**
 * The layout for RentFlow's own team. Deliberately separate from `AppShell`:
 * none of a landlord's menus, prompts or pop-ups belong on a screen that
 * reaches across every customer.
 */
export function AdminShell() {
  const location = useLocation()
  const navigate = useNavigate()
  const user = useAuthStore((state) => state.user)
  const accessToken = useAuthStore((state) => state.accessToken)
  const [menuOpen, setMenuOpen] = useState(false)

  useInactivityLogout()

  const unread = useQuery({
    queryKey: queryKeys.unreadCount,
    queryFn: notificationsApi.unreadCount,
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
    enabled: !!user && !isTokenExpired(accessToken),
  })

  // A route change on a phone should close the drawer, not leave it over the page.
  useEffect(() => setMenuOpen(false), [location.pathname])

  const logout = async () => {
    try {
      await authApi.logout(useAuthStore.getState().refreshToken)
    } catch {
      // The local session ends either way.
    }
    useAuthStore.getState().logout()
    navigate('/login', { replace: true })
  }

  const count = unread.data?.unread ?? 0
  const sidebar = (
    <>
      <nav aria-label="Platform administration" className="flex-1 overflow-y-auto px-3 py-4">
        <ul className="space-y-0.5">
          {ADMIN_NAV.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-2.5 rounded-lg px-2.5 py-2.5 text-sm',
                    isActive
                      ? 'bg-brand-50 font-medium text-brand-700'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900',
                  )
                }
              >
                {item.icon}
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className="border-t border-slate-100 p-3">
        <p className="truncate px-2.5 pb-1 text-sm font-medium text-slate-900">{user?.full_name}</p>
        <button
          type="button"
          onClick={() => void logout()}
          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2.5 text-sm text-slate-600 hover:bg-slate-100 hover:text-danger-700"
        >
          <LogOut className="h-4 w-4" />
          Log out
        </button>
      </div>
    </>
  )

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-50">
      <header className="flex shrink-0 items-center gap-2 border-b border-slate-200 bg-white px-2 py-2 sm:px-4">
        <button
          type="button"
          onClick={() => setMenuOpen(true)}
          aria-label="Open navigation"
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 lg:hidden"
        >
          <Menu className="h-5 w-5" />
        </button>
        <img src="/rent.png" alt="" className="hidden h-8 w-8 shrink-0 rounded-lg sm:block" />
        <p className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-900">
          RentFlow - Platform administration
        </p>
        <Link
          to="/internal/notifications"
          aria-label="Notifications"
          className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100"
        >
          <Bell className="h-5 w-5" />
          {count > 0 && (
            <span className="absolute right-1.5 top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger-600 px-1 text-[10px] font-semibold text-white">
              {count > 9 ? '9+' : count}
            </span>
          )}
        </Link>
      </header>

      <p className="flex shrink-0 items-center gap-2 border-b border-warn-100 bg-warn-50 px-4 py-1.5 text-xs font-medium text-warn-700">
        <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
        Staff only. Changes are audited
      </p>

      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
          {sidebar}
        </aside>

        {menuOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div className="absolute inset-0 bg-slate-900/40" onClick={() => setMenuOpen(false)} aria-hidden />
            <aside className="relative flex h-full w-72 flex-col bg-white shadow-xl">
              <div className="flex justify-end border-b border-slate-100 p-2">
                <button
                  type="button"
                  onClick={() => setMenuOpen(false)}
                  aria-label="Close navigation"
                  className="flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              {sidebar}
            </aside>
          </div>
        )}

        <main className="min-w-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

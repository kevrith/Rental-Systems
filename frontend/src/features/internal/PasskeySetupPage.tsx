import { useQueryClient } from '@tanstack/react-query'
import { LogOut } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { authApi } from '@/api/auth'
import { Alert, Button } from '@/components/ui'
import { PasskeysCard } from '@/features/settings/SettingsPage'
import { useInactivityLogout } from '@/hooks/use-inactivity-logout'
import { queryKeys } from '@/lib/query-client'
import { PASSKEY_UNSUPPORTED, isWebauthnSupported } from '@/lib/webauthn'
import { useAuthStore } from '@/store/auth-store'

/**
 * The only screen a staff account without a passkey can reach. The server
 * refuses the admin API until one is registered; this is where that happens.
 */
export function PasskeySetupPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  // Outside the admin layout, so it needs its own: an unattended screen here
  // would let whoever sits down register their own passkey.
  useInactivityLogout()

  const finish = async () => {
    // The profile says what the admin area will accept, so read it again first.
    await queryClient.refetchQueries({ queryKey: queryKeys.me })
    navigate('/internal', { replace: true })
  }

  const logout = async () => {
    try {
      await authApi.logout(useAuthStore.getState().refreshToken)
    } catch {
      // The local session ends either way.
    }
    useAuthStore.getState().logout()
    queryClient.removeQueries({ queryKey: queryKeys.me })
    navigate('/login', { replace: true })
  }

  return (
    <main className="mx-auto max-w-xl space-y-4 px-4 py-8">
      <h1 className="text-xl font-semibold text-slate-900">Register a passkey</h1>
      <p className="text-sm text-slate-600">
        The admin area needs a passkey (your fingerprint, face or a security key) as well as your
        password. Once this one works, add a second device from My account, so losing one does not
        lock you out.
      </p>

      {isWebauthnSupported() ? (
        <PasskeysCard onRegistered={() => void finish()} />
      ) : (
        <Alert tone="danger">{PASSKEY_UNSUPPORTED}</Alert>
      )}

      <Button variant="ghost" icon={<LogOut className="h-4 w-4" />} onClick={() => void logout()}>
        Log out
      </Button>
    </main>
  )
}

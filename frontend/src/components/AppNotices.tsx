/**
 * Two things a person cannot tell from looking at the screen: that the app has
 * been updated since this page was opened, and that they are on the backup
 * address.
 */
import { RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button, linkButtonClass } from '@/components/ui'

const MAIN_HOST = 'rent.kastra.co.ke'
const CHECK_EVERY_MS = 60 * 60 * 1000

type Address = Pick<Location, 'hostname' | 'pathname' | 'search'>

/**
 * True once a newer version of the app has taken over this open page.
 *
 * The app is saved on the device so it opens at once; updates arrive in the
 * background, but the page already on screen keeps running the old code until
 * it is reloaded.
 */
function useNewVersion(): boolean {
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const workers = navigator.serviceWorker
    if (!workers) return

    // The very first install also takes control, and is not an update.
    let controlled = Boolean(workers.controller)
    const onControllerChange = () => {
      if (controlled) setReady(true)
      controlled = true
    }
    // An installed app can stay open for days, so ask rather than wait.
    const check = () => {
      if (document.visibilityState !== 'visible') return
      void workers
        .getRegistration()
        .then((registration) => registration?.update())
        .catch(() => undefined)
    }

    workers.addEventListener('controllerchange', onControllerChange)
    document.addEventListener('visibilitychange', check)
    const timer = window.setInterval(check, CHECK_EVERY_MS)
    return () => {
      workers.removeEventListener('controllerchange', onControllerChange)
      document.removeEventListener('visibilitychange', check)
      window.clearInterval(timer)
    }
  }, [])

  return ready
}

export function AppNotices({
  location = window.location,
  reload = () => window.location.reload(),
}: {
  location?: Address
  reload?: () => void
}) {
  const updated = useNewVersion()
  const [stayed, setStayed] = useState(false)
  // Not a forced redirect: this address exists for when the main one is down.
  const onBackup = location.hostname.endsWith('.vercel.app') && !stayed

  if (!updated && !onBackup) return null

  return (
    // Above the bottom tab bars, and below dialogs.
    <div
      role="status"
      className="no-print fixed inset-x-3 bottom-20 z-40 mx-auto max-w-md space-y-2"
    >
      {updated && (
        <div className="flex items-center gap-3 rounded-card border border-slate-200 bg-white p-3 shadow-lg">
          <RefreshCw className="h-5 w-5 shrink-0 text-brand-600" aria-hidden />
          <p className="min-w-0 flex-1 text-sm text-slate-900">A new version of the app is ready.</p>
          <Button size="sm" onClick={reload}>
            Reload
          </Button>
        </div>
      )}
      {onBackup && (
        <div className="rounded-card border border-warn-500 bg-white p-3 shadow-lg">
          <p className="text-sm text-slate-900">
            You are on the backup address. Passkeys do not work here.
          </p>
          <div className="mt-2 flex flex-wrap justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setStayed(true)}>
              Stay here
            </Button>
            <a
              className={linkButtonClass('primary', 'sm')}
              href={`https://${MAIN_HOST}${location.pathname}${location.search}`}
            >
              Go to {MAIN_HOST}
            </a>
          </div>
        </div>
      )}
    </div>
  )
}

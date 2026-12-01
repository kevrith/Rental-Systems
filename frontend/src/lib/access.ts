import type { AccessSource, AccessState } from '@/api/types'
import { shortDate } from '@/lib/format'

export interface Access {
  access_state?: AccessState
  access_source?: AccessSource
  access_until?: string | null
}

/** How long an account can add and change data, in a few words. */
export function accessLabel({ access_state, access_source, access_until }: Access): string {
  if (access_state === 'read_only') return 'Read-only'
  if (access_state === 'grace') return 'Grace period'
  const until = access_until ? shortDate(access_until) : null
  if (access_source === 'gift') return until ? `Free until ${until}` : 'Free forever'
  if (access_source === 'payment') return until ? `Paid until ${until}` : 'Paid'
  return until ? `Trial until ${until}` : 'Trial'
}

/** A gift that is still running, as opposed to one already ended or in grace. */
export function hasRunningGift(a: Access): boolean {
  return a.access_source === 'gift' && a.access_state === 'gift'
}

/**
 * Says how long the account has left, and why saving has stopped (US-006).
 */
import { Link } from 'react-router-dom'

import { Badge, linkButtonClass } from '@/components/ui'
import { shortDate } from '@/lib/format'
import type { AuthOrganization } from '@/store/auth-store'

function ranOut(organization: AuthOrganization): string {
  if (organization.access_source === 'trial') return 'Your free trial has ended.'
  if (organization.access_source === 'gift') return 'Your free access has ended.'
  // A cancelled subscription has no grace, so no grace date either.
  return organization.grace_ends_on
    ? 'Your subscription is unpaid.'
    : 'Your subscription has ended.'
}

function PlansLink({ variant }: { variant: 'danger' | 'secondary' }) {
  return (
    <Link to="/settings/billing" className={linkButtonClass(variant, 'sm')}>
      See plans
    </Link>
  )
}

export function AccessBanner({ organization }: { organization?: AuthOrganization }) {
  if (!organization?.access_state) return null

  if (organization.access_state === 'read_only') {
    return (
      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-3 border-b border-danger-100 bg-danger-50 px-4 py-2.5 sm:px-6"
      >
        <p className="text-sm text-danger-700">
          <span className="font-medium">{ranOut(organization)}</span> Your data is safe and fully
          visible, but you cannot add or change anything.
        </p>
        <PlansLink variant="danger" />
      </div>
    )
  }

  if (organization.access_state === 'grace') {
    const opening =
      organization.access_source === 'gift' ? 'Your free access has ended.' : 'Payment is due.'
    return (
      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-3 border-b border-warn-100 bg-warn-50 px-4 py-2.5 sm:px-6"
      >
        <p className="text-sm text-warn-700">
          {`${opening} You can keep working until ${shortDate(organization.grace_ends_on ?? '')}.`}
        </p>
        <PlansLink variant="secondary" />
      </div>
    )
  }

  const days = organization.trial_days_remaining ?? 0
  if (organization.access_state !== 'trial' || days > 7) return null

  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-3 border-b border-warn-100 bg-warn-50 px-4 py-2.5 sm:px-6"
    >
      <p className="text-sm text-warn-700">
        <Badge tone="warn" className="mr-2">
          {days} day{days === 1 ? '' : 's'} left
        </Badge>
        Your free trial ends soon. Upgrade to keep adding properties, tenants and payments.
      </p>
      <PlansLink variant="secondary" />
    </div>
  )
}

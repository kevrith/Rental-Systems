import { MessageCircle, MessageSquare } from 'lucide-react'

import type { MaintenanceRequest } from '@/api/types'
import { LinkButton } from '@/components/ui'
import { internationalPhone, smsUrl, vendorJobMessage, whatsappUrl } from '@/lib/handover'
import { useAuthStore } from '@/store/auth-store'

/**
 * Hands an assigned job to the plumber from the user's own phone.
 *
 * Contractors have no login, and the automatic message may not reach them, so
 * the landlord or caretaker can send the details themselves.
 */
export function PlumberHandoff({ record }: { record: MaintenanceRequest }) {
  const canSend = useAuthStore((state) => state.user?.permissions?.includes('maintenance:create'))
  const { vendor, status } = record

  if (!canSend || !vendor || (status !== 'assigned' && status !== 'in_progress')) return null

  const phone = internationalPhone(vendor.phone_number)
  const message = vendorJobMessage(record)

  return (
    <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-800">
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {`Send the job to ${vendor.name} from your phone`}
      </p>
      <div className="flex flex-wrap gap-2">
        <LinkButton
          href={whatsappUrl(phone, message)}
          target="_blank"
          rel="noreferrer"
          icon={<MessageCircle className="h-4 w-4" />}
          data-touch-target
        >
          WhatsApp
        </LinkButton>
        <LinkButton
          variant="secondary"
          href={smsUrl(phone, message)}
          icon={<MessageSquare className="h-4 w-4" />}
          data-touch-target
        >
          SMS
        </LinkButton>
      </div>
    </div>
  )
}

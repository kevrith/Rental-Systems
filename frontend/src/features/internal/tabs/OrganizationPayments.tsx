import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { internalApi } from '@/api'
import type { DirectPaymentMethod, OrgDetail, SubscriptionPayment } from '@/api/types'
import { Badge, Button, PageLoader } from '@/components/ui'
import { queryKeys } from '@/lib/query-client'
import { kes, shortDate } from '@/lib/format'

import { VoidPaymentDialog } from './VoidPaymentDialog'

const METHOD_NAMES: Record<DirectPaymentMethod, string> = {
  mpesa: 'M-PESA',
  bank: 'Bank',
  cash: 'Cash',
}

function how(payment: SubscriptionPayment): string {
  if (payment.source === 'paystack') return 'Paystack'
  return `${payment.method ? METHOD_NAMES[payment.method] : 'Other'}, recorded by hand`
}

/** Every payment RentFlow has received from one account, with the one that can still be undone. */
export function OrganizationPayments({ org }: { org: OrgDetail }) {
  const [voiding, setVoiding] = useState<SubscriptionPayment | null>(null)
  const payments = useQuery({
    queryKey: queryKeys.internalOrganizationPayments(org.id),
    queryFn: () => internalApi.payments(org.id),
  })

  return (
    <div>
      <p className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-300">
        Payments to RentFlow
      </p>
      {payments.isPending ? (
        <PageLoader />
      ) : !payments.data?.length ? (
        <p className="text-sm text-slate-400">No payments yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className="py-1 pr-3 font-medium">Received</th>
                <th className="py-1 pr-3 font-medium">Amount</th>
                <th className="py-1 pr-3 font-medium">How</th>
                <th className="py-1 pr-3 font-medium">Reference</th>
                <th className="py-1 pr-3 font-medium">Covers</th>
                <th className="py-1 pr-3 font-medium">Status</th>
                <th className="py-1" />
              </tr>
            </thead>
            <tbody>
              {payments.data.map((payment) => (
                <tr key={payment.id} className="border-t border-slate-200 align-top dark:border-slate-700">
                  <td className="whitespace-nowrap py-1.5 pr-3">{shortDate(payment.received_on)}</td>
                  <td className="whitespace-nowrap py-1.5 pr-3 tabular-nums">{kes(payment.amount)}</td>
                  <td className="py-1.5 pr-3">
                    <p>{how(payment)}</p>
                    {payment.recorded_by_name && (
                      <p className="text-xs text-slate-500">{payment.recorded_by_name}</p>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 font-mono text-xs">
                    {payment.external_reference ?? payment.reference_code}
                  </td>
                  <td className="whitespace-nowrap py-1.5 pr-3 text-slate-600 dark:text-slate-300">
                    {shortDate(payment.period_start)} to {shortDate(payment.period_end)}
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={payment.status === 'paid' ? 'success' : 'neutral'}>
                      {payment.status === 'void' ? 'Cancelled' : 'Paid'}
                    </Badge>
                    {payment.void_reason && (
                      <p className="mt-0.5 text-xs text-slate-500">{payment.void_reason}</p>
                    )}
                  </td>
                  <td className="py-1.5 text-right">
                    {payment.can_void && (
                      <Button size="sm" variant="ghost" onClick={() => setVoiding(payment)}>
                        Void
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {voiding && (
        <VoidPaymentDialog org={org} payment={voiding} onClose={() => setVoiding(null)} />
      )}
    </div>
  )
}

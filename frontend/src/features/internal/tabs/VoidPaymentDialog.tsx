import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { internalApi } from '@/api'
import type { OrgDetail, SubscriptionPayment } from '@/api/types'
import { Alert, Button, Dialog, Field, Textarea } from '@/components/ui'
import { errorMessage, kes } from '@/lib/format'

export function VoidPaymentDialog({
  org,
  payment,
  onClose,
}: {
  org: OrgDetail
  payment: SubscriptionPayment
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [reason, setReason] = useState('')

  const save = useMutation({
    mutationFn: () => internalApi.voidPayment(org.id, payment.id, { reason: reason.trim() }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['internal', 'organizations'] })
      onClose()
    },
  })

  return (
    <Dialog open onClose={onClose} title={`Void the ${kes(payment.amount)} payment`} size="md">
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          save.mutate()
        }}
      >
        <p className="text-sm text-slate-600">
          {org.name} goes back to how it was before this payment: the same paid-until date and plan.
          No money moves, so if it was received it has to be returned separately.
        </p>
        <Field label="Reason" hint="Kept in the audit log.">
          <Textarea
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            rows={3}
            maxLength={300}
            required
          />
        </Field>
        {save.isError && <Alert tone="danger">{errorMessage(save.error)}</Alert>}
        <Button
          type="submit"
          className="w-full justify-center"
          variant="danger"
          disabled={reason.trim().length < 5}
          loading={save.isPending}
        >
          Void payment
        </Button>
      </form>
    </Dialog>
  )
}

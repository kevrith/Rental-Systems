import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { internalApi } from '@/api'
import type { OrgDetail } from '@/api/types'
import { Alert, Button, Dialog, Field, Select, Textarea } from '@/components/ui'
import { hasRunningGift } from '@/lib/access'
import { errorMessage } from '@/lib/format'

export function GiftDialog({ org, onClose }: { org: OrgDetail; onClose: () => void }) {
  const queryClient = useQueryClient()
  const ending = hasRunningGift(org)
  const [duration, setDuration] = useState<'year' | 'forever'>('year')
  const [reason, setReason] = useState('')

  const save = useMutation({
    mutationFn: () =>
      ending
        ? internalApi.endGift(org.id, { reason: reason.trim() })
        : internalApi.giveGift(org.id, { duration, reason: reason.trim() }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['internal', 'organizations', 'detail'] })
      onClose()
    },
  })

  return (
    <Dialog
      open
      onClose={onClose}
      title={ending ? `End free access for ${org.name}` : `Give ${org.name} free access`}
      size="md"
    >
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          save.mutate()
        }}
      >
        <p className="text-sm text-slate-600">
          {ending
            ? 'The account keeps full access for 14 more days, then becomes read-only. Nothing is deleted.'
            : 'Everything is included, with no unit limit. Automatic card charges stop.'}
        </p>
        {!ending && (
          <Field label="How long">
            <Select
              value={duration}
              onChange={(event) => setDuration(event.target.value as 'year' | 'forever')}
            >
              <option value="year">One year</option>
              <option value="forever">Forever</option>
            </Select>
          </Field>
        )}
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
          variant={ending ? 'danger' : 'primary'}
          disabled={reason.trim().length < 5}
          loading={save.isPending}
        >
          {ending ? 'End the gift' : 'Give gift'}
        </Button>
      </form>
    </Dialog>
  )
}

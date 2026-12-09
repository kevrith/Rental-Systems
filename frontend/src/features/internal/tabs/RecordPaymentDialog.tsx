import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { internalApi } from '@/api'
import type { BillingInterval, DirectPaymentMethod, OrgDetail, PaymentRequestBody } from '@/api/types'
import { Alert, Button, Dialog, Field, Input, Select } from '@/components/ui'
import { PLANS } from '@/features/marketing/plans'
import { errorMessage, shortDate, todayInNairobi } from '@/lib/format'

const METHOD_HINTS: Record<DirectPaymentMethod, string> = {
  mpesa: 'The M-PESA code, for example QK12AB34.',
  bank: 'The bank reference or transaction number.',
  cash: 'Optional for cash.',
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return settled
}

export function RecordPaymentDialog({ org, onClose }: { org: OrgDetail; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [plan, setPlan] = useState('starter')
  const [interval, setInterval] = useState<BillingInterval>('monthly')
  const [months, setMonths] = useState('1')
  const [typedAmount, setTypedAmount] = useState<string | null>(null)
  const [method, setMethod] = useState<DirectPaymentMethod>('mpesa')
  const [reference, setReference] = useState('')
  const [receivedOn, setReceivedOn] = useState(todayInNairobi())

  const monthsCount = interval === 'monthly' ? Number(months) : 1
  const listPrice = PLANS.find((p) => p.id === plan)?.[interval === 'annual' ? 'annual' : 'monthly']
  // Until staff type what was really received, the amount follows the list price.
  const amount = typedAmount ?? (listPrice ? String(listPrice * monthsCount) : '')

  const body: PaymentRequestBody = {
    plan,
    interval,
    months: monthsCount,
    amount: amount.trim(),
    method,
    reference: reference.trim() || null,
    received_on: receivedOn,
  }
  const filledIn =
    Number(body.amount) > 0 &&
    (method === 'cash' || (body.reference?.length ?? 0) >= 3) &&
    receivedOn !== '' &&
    receivedOn <= todayInNairobi()

  // Wait for typing to pause, then ask the server what this would give.
  const bodyKey = JSON.stringify(body)
  const settledKey = useDebounced(bodyKey, 300)
  const settled = JSON.parse(settledKey) as PaymentRequestBody
  const current = settledKey === bodyKey
  const preview = useQuery({
    queryKey: ['internal', 'payment-preview', org.id, settled] as const,
    queryFn: () => internalApi.previewPayment(org.id, settled),
    enabled: filledIn && current,
    retry: false,
    // Never an answer kept from earlier: the account may have moved since.
    staleTime: 0,
    gcTime: 0,
  })

  const save = useMutation({
    mutationFn: () => internalApi.recordPayment(org.id, body),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['internal', 'organizations'] })
      onClose()
    },
  })

  const ready = filledIn && current && preview.isSuccess

  return (
    <Dialog open onClose={onClose} title={`Record a payment from ${org.name}`} size="md">
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          if (ready) save.mutate()
        }}
      >
        <p className="text-sm text-slate-600">
          For money the customer paid RentFlow directly. It gives the days after those they already
          have, and stops automatic card charges.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Plan">
            <Select value={plan} onChange={(event) => setPlan(event.target.value)}>
              {PLANS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Billing">
            <Select
              value={interval}
              onChange={(event) => setInterval(event.target.value as BillingInterval)}
            >
              <option value="monthly">Monthly</option>
              <option value="annual">Annual</option>
            </Select>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          {interval === 'monthly' && (
            <Field label="Months">
              <Select value={months} onChange={(event) => setMonths(event.target.value)}>
                {Array.from({ length: 12 }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Amount received (KES)" hint="Whatever actually arrived.">
            <Input
              type="number"
              min="0"
              step="0.01"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setTypedAmount(event.target.value)}
            />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="How it came">
            <Select
              value={method}
              onChange={(event) => setMethod(event.target.value as DirectPaymentMethod)}
            >
              <option value="mpesa">M-PESA</option>
              <option value="bank">Bank</option>
              <option value="cash">Cash</option>
            </Select>
          </Field>
          <Field label="Date received">
            <Input
              type="date"
              max={todayInNairobi()}
              value={receivedOn}
              onChange={(event) => setReceivedOn(event.target.value)}
            />
          </Field>
        </div>
        <Field label="Reference" hint={METHOD_HINTS[method]}>
          <Input
            value={reference}
            onChange={(event) => setReference(event.target.value)}
            maxLength={64}
            autoComplete="off"
          />
        </Field>

        {preview.isSuccess && current && (
          <div className="rounded-lg bg-brand-50 px-3 py-2 text-sm text-brand-800">
            <p className="font-semibold">Paid until {shortDate(preview.data.access_until)}</p>
            {org.access_state === 'trial' && (
              <p className="text-xs">The new period starts after the trial ends.</p>
            )}
          </div>
        )}
        {preview.isError && current && <Alert tone="danger">{errorMessage(preview.error)}</Alert>}
        {save.isError && <Alert tone="danger">{errorMessage(save.error)}</Alert>}

        <Button type="submit" className="w-full justify-center" disabled={!ready} loading={save.isPending}>
          Record payment
        </Button>
      </form>
    </Dialog>
  )
}

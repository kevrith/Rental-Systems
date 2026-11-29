import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, Clock, Copy } from 'lucide-react'
import { useState } from 'react'

import { portalApi } from '@/api'
import type { PaymentInstructions } from '@/api/types'
import {
  Alert,
  Button,
  Card,
  CardBody,
  CardHeader,
  CardTitle,
  Dialog,
  Field,
  Input,
  Textarea,
} from '@/components/ui'
import { errorMessage, kes } from '@/lib/format'

const METHODS: Record<PaymentInstructions['kind'], { name: string; label: string; steps: string }> = {
  paybill: {
    name: 'Pay Bill',
    label: 'Business number',
    steps: 'Open M-PESA, choose Lipa na M-PESA, then Pay Bill.',
  },
  till: {
    name: 'Buy Goods and Services',
    label: 'Till number',
    steps: 'Open M-PESA, choose Lipa na M-PESA, then Buy Goods and Services.',
  },
  phone: {
    name: 'Send Money',
    label: 'Phone number',
    steps: 'Open M-PESA and choose Send Money.',
  },
}

/** How to pay the landlord by hand, and how to say that you have. */
export function HowToPay({
  instructions,
  amount,
}: {
  instructions: PaymentInstructions
  amount: string
}) {
  const [claiming, setClaiming] = useState(false)
  const method = METHODS[instructions.kind]
  const owing = Number(amount) > 0

  return (
    <Card>
      <CardHeader>
        <CardTitle>How to pay</CardTitle>
        <span className="text-sm font-medium text-brand-700">{method.name}</span>
      </CardHeader>
      <CardBody className="space-y-3">
        <dl className="divide-y divide-slate-100">
          <CopyRow label={method.label} value={instructions.number} />
          {instructions.account_number && (
            <CopyRow label="Account number" value={instructions.account_number} />
          )}
          {owing && (
            // M-PESA takes whole shillings, typed without commas.
            <CopyRow label="Amount" shown={kes(amount)} value={String(Math.ceil(Number(amount)))} />
          )}
        </dl>
        <p className="text-sm text-slate-600">
          {method.steps} Enter the details above and your M-PESA PIN.
        </p>
        <Button variant="outline" className="w-full justify-center" onClick={() => setClaiming(true)}>
          I have paid
        </Button>
      </CardBody>

      {/* Mounted only while open, so every visit starts from an empty form. */}
      {claiming && <ClaimDialog balance={amount} onClose={() => setClaiming(false)} />}
    </Card>
  )
}

function CopyRow({ label, value, shown }: { label: string; value: string; shown?: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setState('copied')
    } catch {
      // Some phones refuse; the value stays on screen to be selected by hand.
      setState('failed')
    }
  }

  return (
    <div className="flex items-center justify-between gap-3 py-2">
      <div className="min-w-0">
        <dt className="text-xs text-slate-500">{label}</dt>
        <dd className="select-all break-all text-base font-semibold tabular-nums text-slate-900">
          {shown ?? value}
        </dd>
        {state === 'failed' && (
          <p className="text-xs text-warn-700">Could not copy. Press and hold to select it.</p>
        )}
      </div>
      <button
        type="button"
        onClick={copy}
        aria-label={`Copy ${label}`}
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-brand-600 hover:bg-brand-50"
      >
        {state === 'copied' ? <Check className="h-5 w-5" /> : <Copy className="h-5 w-5" />}
      </button>
    </div>
  )
}

function ClaimDialog({ balance, onClose }: { balance: string; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [amount, setAmount] = useState(Number(balance) > 0 ? balance : '')
  const [message, setMessage] = useState('')

  const claim = useMutation({
    mutationFn: () => portalApi.claimPayment({ amount, code_or_message: message }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['portal'] }),
  })

  return (
    <Dialog
      open
      onClose={onClose}
      title={claim.isSuccess ? 'Sent' : 'Tell your landlord you have paid'}
      footer={
        claim.isSuccess ? (
          <Button onClick={onClose}>Done</Button>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              loading={claim.isPending}
              disabled={!(Number(amount) > 0) || !message.trim()}
              onClick={() => claim.mutate()}
            >
              Send
            </Button>
          </>
        )
      }
    >
      {claim.isSuccess ? (
        <Alert tone="success" icon={<Clock className="h-4 w-4" />}>
          Waiting for your landlord to check code {claim.data.claimed_code}. Your balance changes once
          they accept it.
        </Alert>
      ) : (
        <div className="space-y-4">
          <Field label="Amount paid (KES)" required>
            <Input
              type="number"
              min="1"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
            />
          </Field>
          <Field
            label="M-Pesa code or message"
            required
            hint="Type the 10-character code, or paste the whole M-PESA message."
          >
            <Textarea value={message} onChange={(event) => setMessage(event.target.value)} />
          </Field>
          <p className="text-sm text-slate-600">
            Your landlord checks it against their M-PESA before your balance changes.
          </p>
          {claim.isError && <Alert tone="danger">{errorMessage(claim.error)}</Alert>}
        </div>
      )}
    </Dialog>
  )
}

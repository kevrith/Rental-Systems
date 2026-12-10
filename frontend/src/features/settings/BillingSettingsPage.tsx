import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, CheckCircle2, CreditCard } from 'lucide-react'
import { useState } from 'react'

import { organizationApi, subscriptionApi } from '@/api'
import type { BillingInterval, PlanQuote, Subscription, SubscriptionInvoice } from '@/api/types'
import {
  Alert,
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  CardTitle,
  EmptyState,
  Skeleton,
  Table,
  Td,
  Th,
} from '@/components/ui'
import { accessLabel } from '@/lib/access'
import { errorMessage, humanize, kes, shortDate } from '@/lib/format'
import { queryKeys } from '@/lib/query-client'
import type { AuthOrganization } from '@/store/auth-store'

const PLAN_LABELS: Record<string, string> = {
  starter: 'Starter',
  professional: 'Professional',
  business: 'Business',
}

// Safaricom's ceiling for one M-PESA payment; above it Paystack offers card only.
const MPESA_MAX = 150_000

const STATUS_TONE = {
  active: 'success',
  past_due: 'warn',
  lapsed: 'danger',
  cancelled: 'neutral',
} as const

/** The last day paid for is still a working day. */
function hasEnded(subscription: Subscription): boolean {
  return subscription.current_period_end < new Date().toLocaleDateString('en-CA')
}

export function BillingSettingsPage() {
  const queryClient = useQueryClient()
  const [interval, setInterval] = useState<BillingInterval>('monthly')
  const [error, setError] = useState<string | null>(null)

  const quotes = useQuery({ queryKey: queryKeys.billingQuotes, queryFn: subscriptionApi.quotes })
  // Read-only list of what staff have switched on; the page works without it.
  const addons = useQuery({
    queryKey: queryKeys.billingAddons,
    queryFn: subscriptionApi.addons,
    retry: false,
  })
  const subscription = useQuery({
    queryKey: queryKeys.subscription,
    queryFn: subscriptionApi.current,
  })
  const invoices = useQuery({
    queryKey: queryKeys.subscriptionInvoices,
    queryFn: subscriptionApi.invoices,
  })

  const organizationQuery = useQuery({
    queryKey: queryKeys.organization,
    queryFn: organizationApi.me,
  })

  const checkout = useMutation({
    mutationFn: (plan: string) => subscriptionApi.checkout({ plan, interval }),
    onSuccess: (result) => {
      window.location.href = result.authorization_url
    },
    onError: (checkoutError) => setError(errorMessage(checkoutError)),
  })

  const cancel = useMutation({
    mutationFn: subscriptionApi.cancel,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['billing'] })
    },
    onError: (cancelError) => setError(errorMessage(cancelError)),
  })

  if (subscription.isPending || organizationQuery.isPending) return <Skeleton className="h-40" />

  const current = subscription.data
  const organization = organizationQuery.data as unknown as AuthOrganization | undefined
  // While a gift runs there is nothing to pay and nothing to cancel.
  const gifted = organization?.access_state === 'gift'

  return (
    <div className="space-y-5">
      {error && (
        <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
          {error}
        </Alert>
      )}

      {gifted && organization && (
        <Card>
          <CardHeader>
            <CardTitle>{accessLabel(organization)}</CardTitle>
            <Badge tone="success">No charge</Badge>
          </CardHeader>
          <CardBody>
            <p className="text-sm text-slate-600">
              Everything is included, with no unit limit. There is nothing to pay.
            </p>
          </CardBody>
        </Card>
      )}

      {current && !gifted && (
        <CurrentPlan
          subscription={current}
          organization={organization}
          quote={quotes.data?.find((row) => row.plan === current.plan)}
          onCancel={() => cancel.mutate()}
        />
      )}

      {!gifted && addons.data && addons.data.items.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Add-ons</CardTitle>
          </CardHeader>
          <CardBody>
            <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
              {addons.data.items.map((item) => (
                <li key={item.key} className="flex items-baseline justify-between gap-3 py-2">
                  <span>
                    {item.name}
                    <span className="ml-2 text-xs text-slate-400">since {shortDate(item.started_on)}</span>
                  </span>
                  <span className="shrink-0 tabular-nums">{kes(item.monthly)} a month</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-sm text-slate-600 dark:text-slate-400">
              Add-ons add {kes(addons.data.monthly_total)} to each renewal.
            </p>
            <p className="mt-1 text-xs text-slate-500">Contact RentFlow to change your add-ons.</p>
          </CardBody>
        </Card>
      )}

      {!gifted && (
      <Card>
        <CardHeader>
          <CardTitle>{current ? 'Change plan' : 'Choose a plan'}</CardTitle>
          <div className="flex gap-1 rounded-lg bg-slate-100 p-1 text-sm dark:bg-slate-800">
            {(['monthly', 'annual'] as const).map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setInterval(option)}
                className={
                  interval === option
                    ? 'rounded-md bg-white px-3 py-1 font-medium shadow-sm dark:bg-slate-900'
                    : 'rounded-md px-3 py-1 text-slate-500'
                }
              >
                {option === 'monthly' ? 'Monthly' : 'Annual'}
              </button>
            ))}
          </div>
        </CardHeader>
        <CardBody className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {quotes.data?.map((quote) => {
            const period = interval === 'annual' ? quote.annual : quote.monthly
            // Blocked only while there is nothing to pay: a card that renews by
            // itself, or cancelled days still to use.
            const isCurrent =
              current?.plan === quote.plan &&
              current.interval === interval &&
              ((current.status === 'active' && current.auto_renews) ||
                (current.status === 'cancelled' && !hasEnded(current)))
            return (
              <div
                key={quote.plan}
                className="rounded-card border border-slate-200 p-4 dark:border-slate-700"
              >
                <p className="font-semibold text-slate-900 dark:text-slate-100">
                  {PLAN_LABELS[quote.plan] ?? humanize(quote.plan)}
                </p>
                <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">
                  {kes(period.total)}
                </p>
                <p className="text-xs text-slate-500">
                  per {interval === 'annual' ? 'year' : 'month'}
                  {interval === 'annual' ? ' — two months free' : ''}
                </p>
                <p className="mt-2 text-xs text-slate-600">
                  {quote.extra_units
                    ? `Your units: ${quote.units}. ${quote.extra_units} over the ${quote.included} included: ${kes(period.extra_cost)}`
                    : `Your units: ${quote.units}. Within the ${quote.included} included.`}
                </p>
                <Button
                  className="mt-3 w-full justify-center"
                  variant={isCurrent ? 'secondary' : 'primary'}
                  disabled={isCurrent}
                  loading={checkout.isPending && checkout.variables === quote.plan}
                  onClick={() => {
                    setError(null)
                    checkout.mutate(quote.plan)
                  }}
                >
                  {isCurrent ? 'Current plan' : 'Pay now'}
                </Button>
                <p className="mt-1 text-center text-xs text-slate-500">
                  {Number(period.total) > MPESA_MAX ? 'Card only' : 'Card or M-PESA'}
                </p>
              </div>
            )
          })}
        </CardBody>
      </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Billing history</CardTitle>
        </CardHeader>
        <CardBody className="p-0">
          {!invoices.data?.length ? (
            <EmptyState
              icon={<CreditCard className="h-6 w-6" />}
              title="Nothing billed yet"
              description="Invoices for your subscription will appear here."
            />
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>Reference</Th>
                  <Th>Period</Th>
                  <Th>Amount</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {invoices.data.map((invoice) => (
                  <tr key={invoice.id}>
                    <Td className="font-mono text-xs">{invoice.reference_code}</Td>
                    <Td className="text-slate-600 dark:text-slate-300">
                      {shortDate(invoice.period_start)} to {shortDate(invoice.period_end)}
                    </Td>
                    <Td>{kes(invoice.amount)}</Td>
                    <Td>
                      <Badge
                        tone={
                          invoice.status === 'paid'
                            ? 'success'
                            : invoice.status === 'failed'
                              ? 'danger'
                              : 'neutral'
                        }
                      >
                        {invoice.status === 'void' ? 'Cancelled by RentFlow' : humanize(invoice.status)}
                      </Badge>
                      {invoice.source === 'direct' && invoice.status === 'paid' && (
                        <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                          {directLabel(invoice.method)}
                          {invoice.external_reference && (
                            <span className="ml-1 font-mono">{invoice.external_reference}</span>
                          )}
                        </p>
                      )}
                      {invoice.failure_reason && (
                        <p className="mt-0.5 text-xs text-danger-600">{invoice.failure_reason}</p>
                      )}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </CardBody>
      </Card>
    </div>
  )
}

const DIRECT_METHODS = { mpesa: 'M-PESA', bank: 'bank', cash: 'cash' } as const

function directLabel(method: SubscriptionInvoice['method']): string {
  return `Paid to RentFlow directly (${method ? DIRECT_METHODS[method] : 'other'})`
}

function CurrentPlan({
  subscription,
  organization,
  quote,
  onCancel,
}: {
  subscription: Subscription
  organization?: AuthOrganization
  quote?: PlanQuote
  onCancel: () => void
}) {
  const renews = subscription.auto_renews
  const extra = quote
    ? Number((subscription.interval === 'annual' ? quote.annual : quote.monthly).extra_cost)
    : 0
  const cancelled = Boolean(subscription.cancelled_at)
  // Without a card nothing changes the subscription when the period runs out,
  // so the account's paid-until date is what says whether payment is due.
  const owing =
    !renews && !cancelled
      ? organization?.access_state === 'read_only'
        ? ({ tone: 'danger', label: 'Unpaid' } as const)
        : organization?.access_state === 'grace'
          ? ({ tone: 'warn', label: 'Payment due' } as const)
          : null
      : null
  // The account's paid-until date says whether saving has stopped; the
  // subscription only says whether the card could be charged.
  const unpaid = subscription.status === 'past_due' || subscription.status === 'lapsed'
  const lapsed = unpaid && organization?.access_state === 'read_only'
  const pastDue = unpaid && !lapsed
  const ended = Boolean(subscription.cancelled_at) && hasEnded(subscription)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Your plan</CardTitle>
        <Badge tone={owing?.tone ?? STATUS_TONE[subscription.status]}>
          {owing?.label ?? humanize(subscription.status)}
        </Badge>
      </CardHeader>
      <CardBody className="space-y-3">
        {lapsed && (
          <Alert tone="danger" title="Your subscription is unpaid" icon={<AlertCircle className="h-4 w-4" />}>
            Your data is safe and fully visible, but you cannot add or change anything until the
            balance is settled.
          </Alert>
        )}
        {pastDue && (
          <Alert tone="warn" title="We could not charge your card" icon={<AlertCircle className="h-4 w-4" />}>
            {organization?.grace_ends_on
              ? `You can keep working until ${shortDate(organization.grace_ends_on)}. `
              : ''}
            Choose a plan to pay with a working card.
          </Alert>
        )}

        <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
          <Row label="Plan" value={`${PLAN_LABELS[subscription.plan] ?? humanize(subscription.plan)} (${humanize(subscription.interval)})`} />
          <Row
            label={
              renews ? 'Next charge amount' : cancelled ? 'Plan price' : 'Next payment amount'
            }
            value={kes(Number(subscription.amount) + (cancelled && !renews ? 0 : extra))}
          />
          <Row label="Current period ends" value={shortDate(subscription.current_period_end)} />
          <Row
            label={
              ended
                ? 'Ended'
                : subscription.cancelled_at
                  ? 'Access until'
                  : renews
                    ? 'Next charge'
                    : 'Pay by'
            }
            value={shortDate(
              renews && !subscription.cancelled_at
                ? subscription.next_billing_date
                : subscription.current_period_end,
            )}
          />
          <Row
            label="Card"
            value={
              subscription.card_last4
                ? `${humanize(subscription.card_brand ?? 'card')} ending ${subscription.card_last4}`
                : 'None saved'
            }
          />
        </div>

        {renews && !subscription.cancelled_at && (
          <Button variant="secondary" onClick={onCancel}>
            Cancel subscription
          </Button>
        )}
        {ended && (
          <p className="text-sm text-slate-500">
            Your subscription ended on {shortDate(subscription.current_period_end)}. Your records are
            still here. Choose a plan to add or change data again.
          </p>
        )}
        {subscription.cancelled_at && !ended && (
          <p className="flex items-center gap-1.5 text-sm text-slate-500">
            <CheckCircle2 className="h-4 w-4" />
            Cancelled. You keep full access until {shortDate(subscription.current_period_end)}.
          </p>
        )}
      </CardBody>
    </Card>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-slate-500">{label}</p>
      <p className="font-medium text-slate-900 dark:text-slate-100">{value}</p>
    </div>
  )
}

/**
 * What adding units will cost, said before they are added.
 */
import { useQuery } from '@tanstack/react-query'

import { subscriptionApi } from '@/api'
import { kes } from '@/lib/format'
import { queryKeys } from '@/lib/query-client'
import { useAuthStore } from '@/store/auth-store'

const PRICED_PLANS = ['starter', 'professional', 'business']
const ANNUAL_MONTHS_CHARGED = 10

export function ExtraUnitsNotice({ adding }: { adding: number }) {
  const organization = useAuthStore((state) => state.organization)
  const trial = organization?.subscription_plan === 'trial'
  // A trial has no plan yet, so Starter is the one to compare against.
  const plan = trial ? 'starter' : (organization?.subscription_plan ?? '')
  const relevant =
    adding > 0 && organization?.access_state !== 'gift' && PRICED_PLANS.includes(plan)

  // Only someone who manages billing may ask; for anyone else, say nothing.
  const quotes = useQuery({
    queryKey: queryKeys.billingQuotes,
    queryFn: subscriptionApi.quotes,
    enabled: relevant,
    retry: false,
  })
  const current = useQuery({
    queryKey: queryKeys.subscription,
    queryFn: subscriptionApi.current,
    enabled: relevant,
    retry: false,
  })

  const quote = quotes.data?.find((row) => row.plan === plan)
  if (!relevant || !quote) return null

  const over = (units: number) => Math.max(0, units - quote.included)
  const added = over(quote.units + adding) - over(quote.units)
  if (added === 0) return null

  const annual = current.data?.interval === 'annual'
  const cost = added * Number(quote.extra_unit_monthly) * (annual ? ANNUAL_MONTHS_CHARGED : 1)

  return (
    <div
      role="status"
      className="rounded-card border border-warn-100 bg-warn-50 px-4 py-2.5 text-sm text-warn-700"
    >
      {`This adds ${kes(cost)} a ${annual ? 'year' : 'month'}${
        trial ? ' once you subscribe to Starter' : ''
      }.`}
    </div>
  )
}

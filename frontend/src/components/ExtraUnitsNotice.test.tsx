import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { subscriptionApi } from '@/api'
import { ExtraUnitsNotice } from '@/components/ExtraUnitsNotice'
import { kes } from '@/lib/format'
import { useAuthStore, type AuthOrganization } from '@/store/auth-store'

vi.mock('@/api', () => ({ subscriptionApi: { quotes: vi.fn(), current: vi.fn() } }))

const quote = (units: number) => ({
  plan: 'starter',
  units,
  included: 10,
  extra_units: Math.max(0, units - 10),
  extra_unit_monthly: '150',
  monthly: { extra_cost: '0', total: '2000' },
  annual: { extra_cost: '0', total: '20000' },
})

function renderNotice(
  adding: number,
  units: number,
  organization: Partial<AuthOrganization> = {},
  interval: 'monthly' | 'annual' = 'monthly',
) {
  vi.mocked(subscriptionApi.quotes).mockResolvedValue([quote(units)])
  vi.mocked(subscriptionApi.current).mockResolvedValue({ interval } as never)
  useAuthStore.setState({
    organization: {
      id: 'o1',
      name: 'Acacia',
      slug: 'acacia',
      operating_mode: 'owner',
      subscription_plan: 'starter',
      trial_ends_at: null,
      access_state: 'paid',
      access_source: 'payment',
      ...organization,
    },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ExtraUnitsNotice adding={adding} />
    </QueryClientProvider>,
  )
}

describe('the notice when adding units', () => {
  beforeEach(() => vi.clearAllMocks())

  it('gives the cost of the eleventh unit', async () => {
    renderNotice(1, 10)

    expect(await screen.findByRole('status')).toHaveTextContent(`This adds ${kes('150')} a month.`)
  })

  it('totals only the units that go over', async () => {
    renderNotice(5, 8)

    expect(await screen.findByRole('status')).toHaveTextContent(`This adds ${kes('450')} a month.`)
  })

  it('counts a year at ten months for an annual subscriber', async () => {
    renderNotice(1, 10, {}, 'annual')

    expect(await screen.findByRole('status')).toHaveTextContent(`This adds ${kes('1500')} a year.`)
  })

  it('compares a trial against Starter', async () => {
    renderNotice(1, 10, {
      subscription_plan: 'trial',
      access_state: 'trial',
      access_source: 'trial',
    })

    expect(await screen.findByRole('status')).toHaveTextContent(
      `This adds ${kes('150')} a month once you subscribe to Starter.`,
    )
  })

  it.each([
    ['still within the plan', 1, 3, {}],
    ['a gifted account', 5, 50, { access_state: 'gift', access_source: 'gift' }],
    ['an enterprise account', 5, 50, { subscription_plan: 'enterprise' }],
  ] as const)('says nothing for %s', async (_name, adding, units, organization) => {
    const { container } = renderNotice(adding, units, organization)

    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(container).toBeEmptyDOMElement()
  })
})

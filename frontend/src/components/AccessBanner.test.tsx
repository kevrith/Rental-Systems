import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { AccessBanner } from '@/components/AccessBanner'
import { shortDate } from '@/lib/format'
import type { AuthOrganization } from '@/store/auth-store'

const organization: AuthOrganization = {
  id: 'o1',
  name: 'Acacia Rentals',
  slug: 'acacia',
  operating_mode: 'owner',
  subscription_plan: 'trial',
  trial_ends_at: null,
  access_state: 'trial',
  access_source: 'trial',
  access_until: '2027-01-31',
  grace_ends_on: null,
  trial_days_remaining: 20,
}

function renderBanner(changes: Partial<AuthOrganization>) {
  return render(
    <MemoryRouter>
      <AccessBanner organization={{ ...organization, ...changes }} />
    </MemoryRouter>,
  )
}

describe('the access banner', () => {
  it('warns in the last week of a trial, with a way to the plans', () => {
    renderBanner({ trial_days_remaining: 3 })

    expect(screen.getByText(/Your free trial ends soon/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See plans' })).toHaveAttribute(
      'href',
      '/settings/billing',
    )
  })

  it.each([
    ['a trial with weeks left', {}],
    ['a paid account', { access_state: 'paid', access_source: 'payment' }],
    ['a running gift', { access_state: 'gift', access_source: 'gift' }],
  ] as const)('says nothing for %s', (_name, changes) => {
    const { container } = renderBanner(changes)

    expect(container).toBeEmptyDOMElement()
  })

  it.each([
    ['payment', 'Payment is due.'],
    ['gift', 'Your free access has ended.'],
  ] as const)('gives the last day of grace after a %s', (access_source, opening) => {
    renderBanner({ access_state: 'grace', access_source, grace_ends_on: '2027-02-07' })

    expect(screen.getByRole('status')).toHaveTextContent(
      `${opening} You can keep working until ${shortDate('2027-02-07')}.`,
    )
  })

  it.each([
    ['trial', null, 'Your free trial has ended.'],
    ['gift', '2027-02-07', 'Your free access has ended.'],
    ['payment', null, 'Your subscription has ended.'],
    ['payment', '2027-02-07', 'Your subscription is unpaid.'],
  ] as const)('explains read-only after a %s (%s)', (access_source, grace_ends_on, sentence) => {
    renderBanner({ access_state: 'read_only', access_source, grace_ends_on })

    expect(screen.getByRole('status')).toHaveTextContent(sentence)
    expect(screen.getByRole('status')).toHaveTextContent('Your data is safe and fully visible')
    expect(screen.getByRole('link', { name: 'See plans' })).toBeInTheDocument()
  })
})

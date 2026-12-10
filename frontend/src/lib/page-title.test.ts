import { describe, expect, it } from 'vitest'

import { DEFAULT_TITLE, pageTitle } from './page-title'

describe('pageTitle', () => {
  it('names the page in the tab', () => {
    expect(pageTitle('/tenants')).toBe('Tenants · RentFlow Kenya')
    expect(pageTitle('/payments')).toBe('Payments · RentFlow Kenya')
  })

  it('keeps the section name on a page inside it', () => {
    expect(pageTitle('/tenants/3f2a1c')).toBe('Tenants · RentFlow Kenya')
    expect(pageTitle('/settings/billing')).toBe('Settings · RentFlow Kenya')
  })

  it('picks the most specific match, not the first', () => {
    expect(pageTitle('/payments/bank-statements')).toBe('Bank reconciliation · RentFlow Kenya')
    expect(pageTitle('/team/performance')).toBe('Caretaker scores · RentFlow Kenya')
    expect(pageTitle('/maintenance/analytics')).toBe('Maintenance analytics · RentFlow Kenya')
  })

  it('does not match a path that only starts with the same letters', () => {
    expect(pageTitle('/tenantsx')).toBe(DEFAULT_TITLE)
  })

  it('treats the dashboard aliases as the dashboard', () => {
    expect(pageTitle('/overview')).toBe('Dashboard · RentFlow Kenya')
    expect(pageTitle('/dashboard')).toBe('Dashboard · RentFlow Kenya')
  })

  it('falls back to the product name for an unknown page', () => {
    expect(pageTitle('/nowhere')).toBe(DEFAULT_TITLE)
  })
})

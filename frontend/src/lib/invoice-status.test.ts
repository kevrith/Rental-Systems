import { describe, expect, it } from 'vitest'

import { invoiceDisplayStatus } from './invoice-status'

const on = (status: string, due_date: string) =>
  invoiceDisplayStatus({ status, due_date } as never, '2026-11-29')

describe('invoiceDisplayStatus', () => {
  it.each([
    ['paid', '2026-10-10', 'Paid', 'success'],
    ['partially_paid', '2026-10-10', 'Part paid', 'warn'],
    ['overdue', '2026-10-10', 'Overdue', 'danger'],
    ['pending', '2026-10-10', 'Overdue', 'danger'],
    ['pending', '2026-11-29', 'Pending', 'warn'],
    ['cancelled', '2026-10-10', 'Cancelled', 'neutral'],
    ['written_off', '2026-10-10', 'Written off', 'neutral'],
  ])('%s due %s reads %s', (status, due, label, tone) => {
    expect(on(status, due)).toEqual({ label, tone })
  })
})

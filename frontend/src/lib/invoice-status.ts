import type { Invoice } from '@/api/types'
import type { BadgeTone } from '@/components/ui'
import { humanize } from '@/lib/format'

/**
 * The word and colour a tenant or landlord sees for an invoice, so a status
 * means the same thing on every screen.
 *
 * A pending invoice past its due date reads "Overdue" even before the server's
 * scheduled job has restamped it. `today` and `due_date` are `YYYY-MM-DD`, which
 * compare correctly as strings.
 */
export function invoiceDisplayStatus(
  invoice: Pick<Invoice, 'status' | 'due_date'>,
  today: string,
): { label: string; tone: BadgeTone } {
  const status: string = invoice.status

  if (status === 'overdue' || (status === 'pending' && invoice.due_date < today)) {
    return { label: 'Overdue', tone: 'danger' }
  }
  if (status === 'paid') return { label: 'Paid', tone: 'success' }
  if (status === 'partially_paid') return { label: 'Part paid', tone: 'warn' }
  if (status === 'pending') return { label: 'Pending', tone: 'warn' }
  return { label: humanize(status), tone: 'neutral' }
}

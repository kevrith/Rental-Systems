/**
 * The tab title for a signed-in page. Without one every tab, history entry and
 * screen-reader page announcement reads the same, so someone with several tabs
 * open cannot tell the tenants list from the payments list.
 */
export const DEFAULT_TITLE = 'RentFlow Kenya'

const TITLES: [prefix: string, title: string][] = [
  ['/overview', 'Dashboard'],
  ['/dashboard', 'Dashboard'],
  ['/today', 'Today'],
  ['/finances', 'Finances'],
  ['/analytics', 'Analytics'],
  ['/reports', 'Reports'],
  ['/properties', 'Properties'],
  ['/units', 'Units'],
  ['/tenants', 'Tenants'],
  ['/vacancies', 'Vacancies'],
  ['/applications', 'Applications'],
  ['/tenancies', 'Tenancies'],
  ['/lease-templates', 'Lease templates'],
  ['/payments', 'Payments'],
  ['/payments/bank-statements', 'Bank reconciliation'],
  ['/invoices', 'Invoices'],
  ['/arrears', 'Arrears'],
  ['/security/fraud-alerts', 'Fraud alerts'],
  ['/approvals', 'Approvals'],
  ['/maintenance', 'Maintenance'],
  ['/maintenance/analytics', 'Maintenance analytics'],
  ['/fleet', 'Fleet'],
  ['/vendors', 'Vendors'],
  ['/compliance', 'Compliance'],
  ['/inspections', 'Inspections'],
  ['/meter-readings', 'Meter readings'],
  ['/visitor-log', 'Visitor log'],
  ['/bulk', 'Bulk actions'],
  ['/agency', 'Portfolio'],
  ['/agency/owners', 'Owner clients'],
  ['/agency/disbursements', 'Disbursements'],
  ['/owner-portal', 'My portfolio'],
  ['/team', 'Team'],
  ['/team/performance', 'Caretaker scores'],
  ['/automation', 'Automation'],
  ['/developer', 'Developer'],
  ['/referrals', 'Referrals'],
  ['/feedback', 'Feature requests'],
  ['/notifications', 'Notifications'],
  ['/settings', 'Settings'],
]

export function pageTitle(pathname: string): string {
  let best: string | null = null
  let bestLength = -1
  for (const [prefix, title] of TITLES) {
    const matches = pathname === prefix || pathname.startsWith(`${prefix}/`)
    if (matches && prefix.length > bestLength) {
      best = title
      bestLength = prefix.length
    }
  }
  return best ? `${best} · ${DEFAULT_TITLE}` : DEFAULT_TITLE
}

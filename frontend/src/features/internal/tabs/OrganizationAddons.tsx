import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { internalApi } from '@/api'
import type { OrgAddon, OrgDetail } from '@/api/types'
import { Alert, Button, PageLoader } from '@/components/ui'
import { errorMessage, kes, shortDate } from '@/lib/format'
import { queryKeys } from '@/lib/query-client'

/** Add-ons RentFlow staff have switched on for one account, billed from the next renewal. */
export function OrganizationAddons({ org }: { org: OrgDetail }) {
  const queryClient = useQueryClient()
  const key = queryKeys.internalOrganizationAddons(org.id)
  const [error, setError] = useState<string | null>(null)
  const addons = useQuery({ queryKey: key, queryFn: () => internalApi.addons(org.id) })

  const change = useMutation({
    mutationFn: ({ addon, turnOn }: { addon: string; turnOn: boolean }) =>
      turnOn ? internalApi.startAddon(org.id, addon) : internalApi.endAddon(org.id, addon),
    onSuccess: (rows) => {
      setError(null)
      queryClient.setQueryData(key, rows)
    },
    onError: (failure) => setError(errorMessage(failure)),
  })

  if (addons.isPending) return <PageLoader />
  if (addons.isError) return <Alert tone="danger">{errorMessage(addons.error)}</Alert>

  // What the customer will be charged each month: included add-ons cost nothing extra.
  const monthly = addons.data
    .filter((row) => row.active && !row.included)
    .reduce((sum, row) => sum + Number.parseFloat(row.monthly), 0)

  return (
    <div>
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">Add-ons</p>
        <p className="text-sm text-slate-600 dark:text-slate-400">Monthly add-ons: {kes(monthly)}</p>
      </div>

      {error && (
        <div className="mb-3">
          <Alert tone="danger">{error}</Alert>
        </div>
      )}

      <ul className="divide-y divide-slate-200 dark:divide-slate-700">
        {addons.data.map((row) => (
          <AddonRow
            key={row.key}
            row={row}
            busy={change.isPending}
            onChange={(turnOn) => change.mutate({ addon: row.key, turnOn })}
          />
        ))}
      </ul>

      <p className="mt-4 text-xs text-slate-500">
        Billed from the next renewal. The customer is told the new amount first.
      </p>
      <p className="mt-1 text-xs text-slate-500">Features are not locked; this records and bills only.</p>
    </div>
  )
}

function AddonRow({
  row,
  busy,
  onChange,
}: {
  row: OrgAddon
  busy: boolean
  onChange: (turnOn: boolean) => void
}) {
  return (
    <li className="flex items-center justify-between gap-4 py-3">
      <div>
        <p className="text-sm font-medium text-slate-900 dark:text-white">{row.name}</p>
        <p className="text-xs text-slate-500">{kes(row.monthly)} a month</p>
        {row.active && row.started_on && (
          <p className="text-xs text-slate-500">
            On since {shortDate(row.started_on)}
            {row.added_by_name ? ` by ${row.added_by_name}` : ''}
          </p>
        )}
      </div>
      {row.included ? (
        <span className="shrink-0 text-xs text-slate-500">Included in this plan</span>
      ) : (
        <Button
          size="sm"
          variant={row.active ? 'outline' : 'primary'}
          disabled={busy}
          onClick={() => onChange(!row.active)}
        >
          {row.active ? 'Switch off' : 'Switch on'}
        </Button>
      )}
    </li>
  )
}

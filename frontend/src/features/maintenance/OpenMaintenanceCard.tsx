import { useQuery } from '@tanstack/react-query'
import { Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'

import { maintenanceApi } from '@/api'
import {
  Alert,
  Badge,
  Card,
  CardHeader,
  CardTitle,
  EmptyState,
  MAINTENANCE_STATUS_TONE,
  PRIORITY_TONE,
  Skeleton,
} from '@/components/ui'
import { cn } from '@/lib/cn'
import { dateTime, errorMessage, humanize, relative } from '@/lib/format'
import { queryKeys } from '@/lib/query-client'
import { useAuthStore } from '@/store/auth-store'

/**
 * Unfinished maintenance jobs for a home screen, most pressing first.
 *
 * A job stays here until the work is completed, so reading the notification
 * about it is not the last anyone hears of it.
 */
export function OpenMaintenanceCard({
  showWhenEmpty = false,
  className,
}: {
  showWhenEmpty?: boolean
  className?: string
}) {
  const canView = useAuthStore((state) => state.user?.permissions?.includes('maintenance:view'))

  const query = useQuery({
    queryKey: queryKeys.openMaintenance,
    queryFn: maintenanceApi.openSummary,
    enabled: Boolean(canView),
    refetchInterval: 60_000,
  })

  if (!canView) return null

  const summary = query.data

  // "Nothing open" and "could not check" must never look the same.
  if (query.isError && !summary?.open_count) {
    return (
      <Alert tone="danger" className={className} title="Could not load open maintenance">
        {errorMessage(query.error)}
      </Alert>
    )
  }

  if (!summary) return showWhenEmpty ? <Skeleton className={cn('h-28', className)} /> : null
  if (summary.open_count === 0 && !showWhenEmpty) return null

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Wrench className="h-4 w-4 shrink-0 text-slate-400 dark:text-slate-500" />
          {summary.open_count
            ? `Maintenance: ${summary.open_count} open, ${summary.new_count} new`
            : 'Open maintenance'}
        </CardTitle>
        <Link to="/maintenance" className="text-sm text-brand-600 hover:underline">
          View all
        </Link>
      </CardHeader>
      {/* The jobs below are the last ones fetched: a newer one may be missing. */}
      {query.isError && (
        <p role="status" className="px-5 pt-3 text-xs font-medium text-danger-700">
          {`Could not refresh. Showing jobs from ${dateTime(new Date(query.dataUpdatedAt))}.`}
        </p>
      )}
      {summary.items.length ? (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {summary.items.map((job) => (
            <li key={job.id}>
              <Link
                to={`/maintenance/${job.id}`}
                className="flex items-start justify-between gap-3 px-5 py-3 hover:bg-slate-50 dark:hover:bg-slate-800"
                data-touch-target
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                    {job.title}
                  </p>
                  <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                    {`Unit ${job.unit_number} · ${job.property_name}`}
                  </p>
                  <p
                    className={cn(
                      'text-xs',
                      job.is_overdue
                        ? 'font-semibold text-danger-700'
                        : 'text-slate-500 dark:text-slate-400',
                    )}
                  >
                    {job.is_overdue ? 'Overdue' : relative(job.created_at)}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <Badge tone={PRIORITY_TONE[job.priority] ?? 'neutral'}>
                    {humanize(job.priority)}
                  </Badge>
                  <Badge tone={MAINTENANCE_STATUS_TONE[job.status] ?? 'neutral'}>
                    {humanize(job.status)}
                  </Badge>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState title="Nothing outstanding" description="No open maintenance requests." />
      )}
    </Card>
  )
}

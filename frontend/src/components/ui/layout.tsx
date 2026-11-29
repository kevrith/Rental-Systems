/**
 * Layout pieces every screen shares, so headers, headline figures and list rows
 * look and behave the same for every user.
 */
import type { ReactNode } from 'react'

import { cn } from '@/lib/cn'

export function AppHeader({
  title,
  subtitle,
  actions,
}: {
  title: string
  subtitle?: string
  actions?: ReactNode
}) {
  return (
    <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
      <span
        aria-hidden
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-600 text-sm font-semibold text-white"
      >
        {title.trim().charAt(0).toUpperCase()}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-slate-900">{title}</p>
        {subtitle && <p className="truncate text-xs text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
    </header>
  )
}

const BADGE_TEXT = {
  neutral: 'text-brand-700',
  success: 'text-money-700',
  danger: 'text-danger-700',
} as const

/** The one number or task that matters most. At most one per screen. */
export function HeadlinePanel({
  label,
  value,
  badge,
  badgeTone = 'neutral',
  detail,
  children,
}: {
  label: string
  value: string
  badge?: string
  badgeTone?: keyof typeof BADGE_TEXT
  detail?: ReactNode
  children?: ReactNode
}) {
  return (
    <section className="rounded-card bg-brand-700 p-5 text-white">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm">{label}</p>
        {badge && (
          <span
            className={cn(
              'shrink-0 rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold',
              BADGE_TEXT[badgeTone],
            )}
          >
            {badge}
          </span>
        )}
      </div>
      <p className="mt-1 break-words text-3xl font-semibold tabular-nums tracking-tight sm:text-4xl">
        {value}
      </p>
      {detail && <div className="mt-1 text-sm">{detail}</div>}
      {children && <div className="mt-4 space-y-2">{children}</div>}
    </section>
  )
}

/** A stacked list row: what it is on the left, amount and status on the right. */
export function ListRow({
  title,
  subtitle,
  value,
  badge,
  action,
  href,
}: {
  title: ReactNode
  subtitle?: ReactNode
  value?: ReactNode
  badge?: ReactNode
  action?: ReactNode
  href?: string
}) {
  const content = (
    <>
      <div className="min-w-0 flex-1">
        <p className="break-words text-sm font-medium text-slate-900">{title}</p>
        {subtitle && <div className="text-xs text-slate-500">{subtitle}</div>}
      </div>
      {(value || badge || action) && (
        <div className="flex shrink-0 flex-col items-end gap-1">
          {value && <p className="text-sm font-semibold tabular-nums text-slate-900">{value}</p>}
          {badge}
          {action}
        </div>
      )}
    </>
  )
  const layout = 'flex items-center justify-between gap-3 px-5 py-3'

  return (
    <li>
      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          data-touch-target
          className={cn(layout, 'hover:bg-slate-50')}
        >
          {content}
        </a>
      ) : (
        <div className={layout}>{content}</div>
      )}
    </li>
  )
}

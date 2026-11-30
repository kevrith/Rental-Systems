import type { ReactNode } from 'react'

import { PageHeader } from '@/components/PageHeader'

/** Gives a reused admin panel the title it had no need of as a tab. */
export function AdminPage({
  title,
  description,
  children,
}: {
  title: string
  description?: string
  children: ReactNode
}) {
  return (
    <div>
      <PageHeader title={title} description={description} />
      {children}
    </div>
  )
}

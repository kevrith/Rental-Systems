import { Eye } from 'lucide-react'

import { endViewAs, getViewAs } from '@/lib/view-as'

/** Stays on every screen for as long as staff are looking at a customer's account. */
export function ViewAsBanner() {
  const viewing = getViewAs()
  if (!viewing) return null

  return (
    <div
      role="status"
      className="flex shrink-0 flex-wrap items-center justify-between gap-2 bg-warn-700 px-4 py-2 text-sm text-white"
    >
      <p className="flex min-w-0 items-center gap-2 font-medium">
        <Eye className="h-4 w-4 shrink-0" />
        {`Viewing ${viewing.userName} at ${viewing.organizationName}. Read only.`}
      </p>
      <button
        type="button"
        onClick={endViewAs}
        className="rounded-lg border border-white px-3 py-1 font-semibold hover:bg-white hover:text-warn-700"
      >
        Exit
      </button>
    </div>
  )
}

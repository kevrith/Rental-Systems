import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { SyncIndicator } from './SyncIndicator'

vi.mock('@/hooks/use-offline-queue', () => ({
  useOfflineQueue: () => ({
    state: 'synced',
    online: true,
    syncing: false,
    pending: [],
    failed: [],
    conflicts: [],
    stale: [],
    items: [],
    sync: vi.fn(),
    discard: vi.fn(),
  }),
}))

describe('SyncIndicator', () => {
  it('is a full-size tap target even when it shows only the dot', () => {
    render(<SyncIndicator compact />)

    const button = screen.getByRole('button', { name: /sync status/i })
    expect(button).toHaveClass('min-h-10', 'min-w-10')
  })
})

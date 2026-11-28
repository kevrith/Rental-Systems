import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { maintenanceApi } from '@/api'
import type { OpenMaintenanceSummary } from '@/api/types'
import { useAuthStore } from '@/store/auth-store'

import { OpenMaintenanceCard } from './OpenMaintenanceCard'

vi.mock('@/api', () => ({ maintenanceApi: { openSummary: vi.fn() } }))

const summary: OpenMaintenanceSummary = {
  open_count: 3,
  new_count: 1,
  items: [
    {
      id: 'r1',
      title: 'Burst pipe',
      unit_number: 'B4',
      property_name: 'Kilimani Heights',
      priority: 'emergency',
      status: 'submitted',
      is_overdue: false,
      created_at: '2026-11-27T08:00:00Z',
    },
    {
      id: 'r2',
      title: 'Leaking tap',
      unit_number: 'C2',
      property_name: 'Kilimani Heights',
      priority: 'routine',
      status: 'in_progress',
      is_overdue: true,
      created_at: '2026-11-01T08:00:00Z',
    },
  ],
}

const nothingOpen: OpenMaintenanceSummary = { open_count: 0, new_count: 0, items: [] }

const ERROR = 'Could not load open maintenance'

function signIn(permissions: string[]) {
  useAuthStore.setState({ user: { id: 'u1', role: 'owner', permissions } as never })
}

function renderCard(showWhenEmpty = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <OpenMaintenanceCard showWhenEmpty={showWhenEmpty} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...view, client }
}

const settled = (client: QueryClient) => waitFor(() => expect(client.isFetching()).toBe(0))

beforeEach(() => {
  vi.mocked(maintenanceApi.openSummary).mockReset().mockResolvedValue(summary)
  signIn(['maintenance:view'])
})

describe('OpenMaintenanceCard', () => {
  it('shows the counts, rows and links', async () => {
    renderCard()

    expect(await screen.findByText('Maintenance: 3 open, 1 new')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View all' })).toHaveAttribute('href', '/maintenance')
    expect(screen.getByRole('link', { name: /burst pipe/i })).toHaveAttribute('href', '/maintenance/r1')
    expect(screen.getByText('Unit B4 · Kilimani Heights')).toBeInTheDocument()
    expect(screen.getByText('Emergency')).toBeInTheDocument()
    expect(screen.getByText('In progress')).toBeInTheDocument()
  })

  it('marks an overdue job as Overdue', async () => {
    renderCard()

    expect(await screen.findByRole('link', { name: /leaking tap/i })).toHaveTextContent('Overdue')
    expect(screen.getByRole('link', { name: /burst pipe/i })).not.toHaveTextContent('Overdue')
  })

  it('renders nothing when nothing is open', async () => {
    vi.mocked(maintenanceApi.openSummary).mockResolvedValue(nothingOpen)
    const { container, client } = renderCard()

    await settled(client)

    expect(maintenanceApi.openSummary).toHaveBeenCalled()
    expect(container).toBeEmptyDOMElement()
  })

  it('says Nothing outstanding when asked to show an empty card', async () => {
    vi.mocked(maintenanceApi.openSummary).mockResolvedValue(nothingOpen)
    renderCard(true)

    expect(await screen.findByText('Nothing outstanding')).toBeInTheDocument()
  })

  it('shows an error when loading fails', async () => {
    vi.mocked(maintenanceApi.openSummary).mockRejectedValue(new Error('boom'))
    renderCard()

    expect(await screen.findByText(ERROR)).toBeInTheDocument()
  })

  it('shows an error when a refresh fails after an empty result', async () => {
    vi.mocked(maintenanceApi.openSummary).mockResolvedValueOnce(nothingOpen)
    vi.mocked(maintenanceApi.openSummary).mockRejectedValue(new Error('boom'))
    const { client } = renderCard()
    await settled(client)

    await act(() => client.refetchQueries())

    expect(await screen.findByText(ERROR)).toBeInTheDocument()
  })

  it('keeps the last jobs on screen and says they are old when a refresh fails', async () => {
    vi.mocked(maintenanceApi.openSummary).mockResolvedValueOnce(summary)
    vi.mocked(maintenanceApi.openSummary).mockRejectedValue(new Error('boom'))
    const { client } = renderCard()
    await screen.findByText('Maintenance: 3 open, 1 new')
    expect(screen.queryByText(/could not refresh/i)).not.toBeInTheDocument()

    await act(() => client.refetchQueries())

    expect(await screen.findByRole('status')).toHaveTextContent(/^Could not refresh\. Showing jobs from .+\.$/)
    expect(screen.getByText('Maintenance: 3 open, 1 new')).toBeInTheDocument()
    expect(screen.queryByText(ERROR)).not.toBeInTheDocument()
  })

  it('neither fetches nor renders without maintenance:view', () => {
    signIn([])
    const { container } = renderCard(true)

    expect(maintenanceApi.openSummary).not.toHaveBeenCalled()
    expect(container).toBeEmptyDOMElement()
  })
})

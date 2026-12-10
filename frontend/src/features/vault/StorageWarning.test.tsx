import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { HttpResponse, http } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'

import type { VaultUsage } from '@/api/types'
import { API_BASE_URL } from '@/lib/api-client'

import { StorageWarning } from './StorageWarning'

const GB = 1024 ** 3

let answer: () => Response = () => HttpResponse.json({})

const server = setupServer(http.get(`${API_BASE_URL}/vault/usage`, () => answer()))
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

function usage(totalGb: number, limitGb: number | null): VaultUsage {
  return {
    total_documents: 12,
    total_bytes: totalGb * GB,
    limit_bytes: limitGb === null ? null : limitGb * GB,
    by_category: [],
  }
}

function renderWarning(body: VaultUsage | 'error') {
  answer = () =>
    body === 'error' ? HttpResponse.json({ detail: 'nope' }, { status: 500 }) : HttpResponse.json(body)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(
    <QueryClientProvider client={client}>
      <StorageWarning />
    </QueryClientProvider>,
  )
  return view
}

describe('Storage warning', () => {
  it('says nothing below 90%', async () => {
    const { container } = renderWarning(usage(4.4, 5))
    await new Promise((resolve) => setTimeout(resolve, 100))

    expect(container).toBeEmptyDOMElement()
  })

  it('warns from 90%, with what is used and what to do', async () => {
    renderWarning(usage(4.5, 5))

    expect(await screen.findByText('Your document storage is almost full')).toBeInTheDocument()
    expect(screen.getByText(/You have used 90% \(4\.5 GB of 5\.0 GB\)/)).toBeInTheDocument()
    expect(screen.getByText(/contact RentFlow about extra storage/i)).toBeInTheDocument()
  })

  it('says it is full at 100%, and that new uploads will be refused', async () => {
    renderWarning(usage(5, 5))

    expect(await screen.findByText('Your document storage is full')).toBeInTheDocument()
    expect(screen.getByText(/New uploads will be refused/)).toBeInTheDocument()
  })

  it('still says full when the account is over the limit', async () => {
    // A storage add-on that ended leaves the files in place, over the new limit.
    renderWarning(usage(7, 5))

    expect(await screen.findByText('Your document storage is full')).toBeInTheDocument()
  })

  it('stays silent on an unlimited plan', async () => {
    const { container } = renderWarning(usage(80, null))
    await new Promise((resolve) => setTimeout(resolve, 100))

    expect(container).toBeEmptyDOMElement()
  })

  it('stays silent when usage cannot be read', async () => {
    const { container } = renderWarning('error')
    await new Promise((resolve) => setTimeout(resolve, 100))

    expect(container).toBeEmptyDOMElement()
  })
})

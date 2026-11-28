import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import type { MaintenanceRequest, MaintenanceStatus } from '@/api/types'
import { vendorJobMessage } from '@/lib/handover'
import { useAuthStore } from '@/store/auth-store'

import { PlumberHandoff } from './PlumberHandoff'

const job = {
  id: 'r1',
  reference_code: 'MNT-0001',
  title: 'Burst pipe',
  property_name: 'Kilimani Heights',
  unit_number: 'B4',
  priority: 'emergency',
  status: 'assigned',
  expected_completion_date: '2026-11-30',
  vendor: { id: 'v1', name: 'John Mwangi', phone_number: '0712 345 678' },
} as MaintenanceRequest

function signIn(permissions: string[]) {
  useAuthStore.setState({ user: { id: 'u1', role: 'owner', permissions } as never })
}

beforeEach(() => signIn(['maintenance:create']))

describe('PlumberHandoff', () => {
  it.each<MaintenanceStatus>(['assigned', 'in_progress'])('offers both links when %s', (status) => {
    render(<PlumberHandoff record={{ ...job, status }} />)

    const message = encodeURIComponent(vendorJobMessage(job))
    expect(screen.getByText('Send the job to John Mwangi from your phone')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'WhatsApp' })).toHaveAttribute(
      'href',
      `https://wa.me/254712345678?text=${message}`,
    )
    expect(screen.getByRole('link', { name: 'SMS' })).toHaveAttribute(
      'href',
      `sms:+254712345678?body=${message}`,
    )
  })

  it('keeps a title with &, # and a new line whole', () => {
    const awkward = { ...job, title: 'Sink & tap #2\nstill leaking' }
    render(<PlumberHandoff record={awkward} />)

    const whatsapp = screen.getByRole('link', { name: 'WhatsApp' }).getAttribute('href')!
    expect(new URL(whatsapp).searchParams.get('text')).toBe(vendorJobMessage(awkward))
    const sms = screen.getByRole('link', { name: 'SMS' }).getAttribute('href')!
    expect(decodeURIComponent(sms.split('?body=')[1])).toBe(vendorJobMessage(awkward))
  })

  it.each<MaintenanceStatus>(['approved', 'completed', 'closed'])('renders nothing when %s', (status) => {
    const { container } = render(<PlumberHandoff record={{ ...job, status }} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing without a vendor', () => {
    const { container } = render(<PlumberHandoff record={{ ...job, vendor: null }} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing without maintenance:create', () => {
    signIn(['maintenance:view'])
    const { container } = render(<PlumberHandoff record={job} />)
    expect(container).toBeEmptyDOMElement()
  })
})

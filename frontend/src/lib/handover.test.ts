import { describe, expect, it } from 'vitest'

import type { MaintenanceRequest } from '@/api/types'

import {
  internationalPhone,
  lifetimeLabel,
  phoneDigits,
  smsUrl,
  vendorJobMessage,
  whatsappShareUrl,
  whatsappUrl,
} from './handover'

describe('handover links', () => {
  it('strips everything but digits for WhatsApp', () => {
    expect(phoneDigits('+254 712-345 678')).toBe('254712345678')
  })

  it('builds a wa.me link with the message encoded', () => {
    const url = whatsappUrl('+254712345678', 'Your code is 123456 & it expires')
    expect(url).toBe(
      'https://wa.me/254712345678?text=Your%20code%20is%20123456%20%26%20it%20expires',
    )
  })

  it('builds a share link with no recipient', () => {
    expect(whatsappShareUrl('Please send me a link')).toBe(
      'https://wa.me/?text=Please%20send%20me%20a%20link',
    )
  })

  it('builds an sms: link that keeps the plus sign on the number', () => {
    expect(smsUrl('+254712345678', 'Hi there')).toBe('sms:+254712345678?body=Hi%20there')
  })

  it('does not let a link in the message break out of the query string', () => {
    const url = whatsappUrl('+254712345678', 'sign: https://x.test/sign/abc?a=1&b=2')
    expect(url.split('?')).toHaveLength(2)
    expect(url).toContain('%26b%3D2')
  })

  it('describes lifetimes in plain words', () => {
    expect(lifetimeLabel(900)).toBe('15 minutes')
    expect(lifetimeLabel(60)).toBe('1 minute')
    expect(lifetimeLabel(7200)).toBe('2 hours')
    expect(lifetimeLabel(72 * 3600)).toBe('3 days')
  })
})

describe('internationalPhone', () => {
  it.each([
    ['0712 345 678', '+254712345678'],
    ['712345678', '+254712345678'],
    ['254712345678', '+254712345678'],
    ['+254 712-345-678', '+254712345678'],
    ['+44 7700 900123', '+447700900123'],
  ])('writes %s as %s', (typed, expected) => {
    expect(internationalPhone(typed)).toBe(expected)
  })
})

describe('vendorJobMessage', () => {
  const job = {
    reference_code: 'MNT-0001',
    title: 'Burst pipe',
    property_name: 'Kilimani Heights',
    unit_number: 'B4',
    priority: 'emergency',
    expected_completion_date: '2026-11-30',
  } as MaintenanceRequest

  it('carries the reference, title, property, unit, priority and due date', () => {
    expect(vendorJobMessage(job)).toBe(
      'Job MNT-0001: Burst pipe. Kilimani Heights, unit B4. Priority: emergency. Please complete by 30 Nov 2026.',
    )
  })

  it('leaves out what is not known', () => {
    expect(
      vendorJobMessage({ ...job, property_name: null, unit_number: null, expected_completion_date: null }),
    ).toBe('Job MNT-0001: Burst pipe. Priority: emergency.')
  })

  it('does not double the full stop on a title that has its own', () => {
    expect(vendorJobMessage({ ...job, title: 'No water!' })).toContain('Job MNT-0001: No water! Kilimani')
  })
})

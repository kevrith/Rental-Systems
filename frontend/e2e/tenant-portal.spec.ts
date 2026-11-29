import { expect, test, type Page } from '@playwright/test'

/**
 * The tenant portal on real screen sizes.
 *
 * No backend: the API is answered here, with deliberately awkward values (a very
 * long organisation name, a seven-figure balance) because those are what push a
 * phone layout sideways. Screenshots are written for a person to look at.
 */

const ORGANISATION = 'Example Properties and Facilities Management Limited'

const WIDTHS = [320, 375, 1280]

const PAGES = [
  { path: '/portal', name: 'home' },
  { path: '/portal/payments', name: 'payments' },
  { path: '/portal/documents', name: 'documents' },
  { path: '/portal/maintenance', name: 'requests' },
  { path: '/portal/signature', name: 'signature' },
  { path: '/portal/privacy', name: 'privacy' },
]

const user = {
  id: 'u1',
  organization_id: 'o1',
  full_name: 'Sam Tenant',
  email: 'sam@example.com',
  phone_number: '+254700000000',
  role: 'tenant',
  is_active: true,
  is_email_verified: true,
  is_phone_verified: true,
  permissions: [],
}

const invoice = (id: string, month: string, status: string, paid: string) => ({
  id,
  reference_code: `INV-2026-${month}-${id.toUpperCase()}`,
  period_start: `2026-${month}-01`,
  due_date: `2026-${month}-10`,
  total: '625000.00',
  amount_paid: paid,
  status,
})

const RESPONSES: Record<string, unknown> = {
  '/auth/me': user,
  '/portal/home': {
    tenant_id: 't1',
    full_name: 'Sam Tenant',
    reference_code: 'TNT-1',
    phone_number: '+254700000000',
    tenancy_id: 'tc1',
    tenancy_reference: 'TCY-1',
    property_name: 'Example Court Apartments, Block C',
    unit_number: 'B4',
    monthly_rent: '625000.00',
    balance: '1250000.00',
    next_due_date: '2026-10-10',
    lease_end_date: '2027-12-31',
    lease_document_id: null,
    organization_name: ORGANISATION,
  },
  '/portal/invoices': [
    invoice('a1', '11', 'pending', '0.00'),
    invoice('a2', '10', 'partially_paid', '125000.00'),
    invoice('a3', '09', 'paid', '625000.00'),
  ],
  '/portal/payment-methods': {
    mpesa: true,
    bank_transfer: true,
    instructions: { kind: 'paybill', number: '000000', account_number: 'EXAMPLE-COURT-BLOCK-C-B4' },
  },
  '/portal/payments': [
    {
      id: 'p1',
      amount: '625000.00',
      method: 'mpesa',
      status: 'confirmed',
      mpesa_receipt: 'ABC1234567',
      paid_at: '2026-09-08T09:00:00Z',
      created_at: '2026-09-08T09:00:00Z',
      receipt_url: 'https://example.com/receipt.pdf',
    },
  ],
  '/portal/documents': [
    {
      id: 'd1',
      category: 'lease',
      filename: 'lease-agreement-example-court-block-c-unit-b4-signed-copy.pdf',
      url: 'https://example.com/lease.pdf',
      created_at: '2026-01-01T00:00:00Z',
    },
  ],
  '/portal/maintenance': [
    {
      id: 'm1',
      reference_code: 'MNT-1',
      title: 'Kitchen tap leaking',
      description: 'It has been dripping since Tuesday and the cabinet is getting wet.',
      status: 'in_progress',
      priority: 'urgent',
      created_at: '2026-11-01T00:00:00Z',
      info_requested: null,
      rejection_reason: null,
      resolution_notes: null,
      tenant_rating: null,
    },
  ],
  '/portal/signature': { signature: null },
}

/** An unsigned token the app will treat as still valid. */
function fakeToken(): string {
  const payload = { exp: Math.floor(Date.now() / 1000) + 3600 }
  return `x.${Buffer.from(JSON.stringify(payload)).toString('base64')}.x`
}

async function signInAsTenant(page: Page) {
  const session = JSON.stringify({
    state: { accessToken: fakeToken(), refreshToken: 'x', user, organization: null },
    version: 0,
  })
  await page.addInitScript((value) => localStorage.setItem('rentflow-auth', value), session)
  await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^.*\/api\/v1/, '')
    return route.fulfill({ json: RESPONSES[path] ?? [] })
  })
}

test.use({ serviceWorkers: 'block' })

for (const width of WIDTHS) {
  test(`tenant portal fits a ${width}px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height: width < 600 ? 740 : 800 })
    await signInAsTenant(page)

    for (const { path, name } of PAGES) {
      await page.goto(path)
      await expect(page.getByRole('button', { name: 'Log out' })).toBeInViewport()
      await expect(page.getByRole('banner').getByText(ORGANISATION)).toBeVisible()
      await page.waitForLoadState('networkidle')
      if (name === 'home') {
        // On the headline panel and again on the "How to pay" card.
        await expect(page.getByText('KES 1,250,000.00').first()).toBeInViewport()
        await expect(page.getByRole('button', { name: 'Copy Business number' })).toBeVisible()
      }
      const overflow = await page.evaluate(() => document.body.scrollWidth)
      expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(width)
      await page.screenshot({
        path: `test-results/screens/${name}-${width}.png`,
        fullPage: true,
      })
    }
  })
}

test('the bottom of the home screen can be scrolled clear of the tabs', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 })
  await signInAsTenant(page)
  await page.goto('/portal')

  const last = page.getByRole('button', { name: 'Give notice' })
  await last.evaluate((element) => element.scrollIntoView({ block: 'end' }))
  await page.mouse.wheel(0, 2000)

  // A trial click fails if the tab bar is on top of the button.
  await last.click({ trial: true, timeout: 3000 })
  await page.screenshot({ path: 'test-results/screens/home-scrolled-375.png' })
})

test('a tenant can open the "I have paid" form on a small phone', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await signInAsTenant(page)
  await page.goto('/portal')

  await page.getByRole('button', { name: 'I have paid' }).click()

  await expect(page.getByRole('button', { name: 'Send' })).toBeInViewport()
  expect(await page.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(320)
  await page.screenshot({ path: 'test-results/screens/claim-320.png' })
})

test('a phone set to dark still gets the light app', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await signInAsTenant(page)
  await page.goto('/portal')

  await expect(page.getByText('KES 1,250,000.00').first()).toBeVisible()
  await expect(page.locator('html')).not.toHaveClass(/dark/)
})

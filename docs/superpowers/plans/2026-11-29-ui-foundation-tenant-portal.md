# Interface foundation and tenant portal: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rounds 1 and 2 of the redesign: one light, consistent standard, applied to the whole tenant portal.

**Architecture:** Three shared layout components and one status helper are added beside the existing component kit, then the tenant screens are rebuilt on them. A source-scan test stops converted files drifting back. No API or data changes.

**Tech Stack:** React 19, Tailwind 4, TanStack Query, date-fns, lucide-react, Vitest with Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-28-professional-ui-design.md`

## Global Constraints

- Colours come from the tokens in `index.css`: `brand-600` #0065D2 actions, `brand-700` #004EAD headline panel and hover, `money-700` paid, `warn-700` pending, `danger-700` overdue. No raw hex in components.
- Pages `slate-50`, cards white with `slate-200` border. Text `slate-900`, secondary `slate-600` or `slate-500`. Never `text-slate-300` or `text-slate-400`.
- Light only. Keep the `@custom-variant dark` line in `index.css`: without it Tailwind's `dark:` classes would follow the device again.
- 375px first, nothing scrolls sideways at 320px, touch targets at least 44px.
- Text contrast at least 4.5:1. A status is always a word as well as a colour.
- No new dependencies, features, API or permission changes. No emojis; icons from lucide-react.
- All paths below are under `frontend/` unless they start with `docs/`.
- Commit and push only when Kelvin says. No Claude attribution lines. The repository is public.
- Other sessions may share this folder: check `git status` first and stage files by name.

## Review Focus

1. A long organisation or tenant name at 320px: it truncates, and the settings and log out buttons stay on screen (Task 4).
2. The home data is still loading or failed: the portal header and tabs still render (Task 4).
3. Balance is zero but a due date is present: "Paid up", never "Overdue" (Task 5).
4. A status the app does not know: shown as readable words in a neutral badge (Task 2).
5. A balance such as KES 1,250,000.00 at 320px: the panel does not overflow (Task 8).

---

### Task 1: Light only

**Files:**
- Delete: `src/components/ThemeToggle.tsx`, `src/store/theme-store.ts`, `src/store/theme-store.test.ts`
- Modify: `src/components/layout/AppShell.tsx`, `src/features/marketing/LandingPage.tsx`, `src/features/help/HelpCenterPage.tsx`, `src/index.css`, `docs/frontend-dark-mode.md`
- Test: `src/test/ui-standard.test.ts`

**Interfaces:**
- Produces: `src/test/ui-standard.test.ts`, which Tasks 3 to 7 extend through its `CONVERTED` list.

- [ ] **Step 1: Write the failing tests**

```ts
import { describe, expect, it } from 'vitest'

const sources = import.meta.glob(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}'], {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>
const css = import.meta.glob('../index.css', { query: '?raw', import: 'default', eager: true }) as Record<string, string>

describe('light only', () => {
  it('has no theme switch or theme store', () => {
    const users = Object.entries(sources).filter(([, text]) => /ThemeToggle|useThemeStore/.test(text))
    expect(users.map(([path]) => path)).toEqual([])
  })
  it('keeps dark classes tied to a class nothing sets', () => {
    expect(Object.values(css)[0]).toContain('@custom-variant dark (&:where(.dark, .dark *));')
    const setters = Object.entries(sources).filter(([, t]) => /classList\.(add|toggle)\(\s*'dark'/.test(t))
    expect(setters.map(([path]) => path)).toEqual([])
  })
})
```

- [ ] **Step 2:** Run `npx vitest run src/test/ui-standard.test.ts`. Expected: FAIL, listing the toggle's users and the theme store.
- [ ] **Step 3:** Delete the three files, remove `<ThemeToggle />` and its imports from the three screens, remove the `html.dark` rules from `index.css` (keep the custom variant), and rewrite the status section of `docs/frontend-dark-mode.md` to say dark mode is switched off. Leave existing `dark:` classes in place.
- [ ] **Step 4:** Run `npx vitest run && npx tsc -b`. Expected: all pass. A saved `rentflow-theme` value is now ignored because nothing reads it.

### Task 2: One wording and colour for invoice status

**Files:**
- Create: `src/lib/invoice-status.ts`, `src/lib/invoice-status.test.ts`
- Modify: `src/components/ui/index.tsx` (`INVOICE_STATUS_TONE.pending` becomes `'warn'`)

**Interfaces:**
- Produces: `invoiceDisplayStatus(invoice: Pick<Invoice, 'status' | 'due_date'>, today: string): { label: string; tone: BadgeTone }`, with `today` as `YYYY-MM-DD`. Export `BadgeTone` from the kit if it is not exported.

- [ ] **Step 1: Write the failing test**

```ts
const on = (status: string, due_date: string) =>
  invoiceDisplayStatus({ status, due_date } as never, '2026-11-29')

it.each([
  ['paid', '2026-10-10', 'Paid', 'success'],
  ['partially_paid', '2026-10-10', 'Part paid', 'warn'],
  ['overdue', '2026-10-10', 'Overdue', 'danger'],
  ['pending', '2026-10-10', 'Overdue', 'danger'],
  ['pending', '2026-11-29', 'Pending', 'warn'],
  ['cancelled', '2026-10-10', 'Cancelled', 'neutral'],
  ['written_off', '2026-10-10', 'Written off', 'neutral'],
])('%s due %s reads %s', (status, due, label, tone) => {
  expect(on(status, due)).toEqual({ label, tone })
})
```

- [ ] **Step 2:** Run `npx vitest run src/lib/invoice-status.test.ts`. Expected: FAIL, module not found.
- [ ] **Step 3:** Implement the function; unknown statuses use `humanize` from `@/lib/format`.
- [ ] **Step 4:** Run `npx vitest run`. Expected: all pass.

### Task 3: Shared layout pieces and readable text

**Files:**
- Create: `src/components/ui/layout.tsx`, `src/components/ui/layout.test.tsx`
- Modify: `src/components/ui/index.tsx`, `src/components/PageHeader.tsx`, `src/test/ui-standard.test.ts`

**Interfaces:**
- Produces:
  - `AppHeader(props: { title: string; subtitle?: string; actions?: ReactNode })`: sticky white header, a `brand-600` tile with the title's first letter, title and subtitle truncated.
  - `HeadlinePanel(props: { label: string; value: string; badge?: string; detail?: ReactNode; children?: ReactNode })`: `bg-brand-700` white panel, large tabular figure that wraps rather than overflows, badge as a white pill.
  - `ListRow(props: { title: ReactNode; subtitle?: ReactNode; value?: ReactNode; badge?: ReactNode; action?: ReactNode; href?: string })`: an `<li>`; text left, value, badge and action right; with `href`, the row is a link opening in a new tab.

- [ ] **Step 1: Write the failing tests**

```tsx
it('headline panel shows label, figure, badge and detail', () => {
  render(<HeadlinePanel label="Balance due" value="KES 8,000.00" badge="Overdue" detail="Overdue since 10 Oct 2026" />)
  for (const text of ['Balance due', 'KES 8,000.00', 'Overdue', 'Overdue since 10 Oct 2026'])
    expect(screen.getByText(text)).toBeTruthy()
})
it('header shows the initial, title and subtitle', () => {
  render(<AppHeader title="Example Properties" subtitle="Hello, Sam" />)
  expect(screen.getByText('E')).toBeTruthy()
  expect(screen.getByText('Example Properties').className).toContain('truncate')
  expect(screen.getByText('Hello, Sam')).toBeTruthy()
})
it('a row with an address is a link', () => {
  render(<ul><ListRow title="Lease.pdf" href="https://example.com/lease.pdf" /></ul>)
  expect(screen.getByRole('link').getAttribute('target')).toBe('_blank')
})
```

Add to `ui-standard.test.ts`:

```ts
const CONVERTED = ['../components/ui/index.tsx', '../components/ui/layout.tsx', '../components/PageHeader.tsx']

it.each(CONVERTED)('%s uses no faint text', (path) => {
  expect(sources[path]).toBeDefined()
  // `dark:` variants are inert and `placeholder:` is not content.
  expect(sources[path].match(/(?<![:\w-])text-slate-[34]00/g)).toBeNull()
})
```

- [ ] **Step 2:** Run `npx vitest run src/components/ui src/test`. Expected: FAIL (missing module; faint text found).
- [ ] **Step 3:** Implement the three components. In the kit and `PageHeader`, replace faint text with `text-slate-500`.
- [ ] **Step 4:** Run `npx vitest run && npx tsc -b && npx oxlint`. Expected: pass, no lint errors.

### Task 4: Portal header and tabs

**Files:**
- Modify: `src/features/portal/PortalShell.tsx`, `src/test/ui-standard.test.ts` (add it to `CONVERTED`)
- Test: `src/features/portal/PortalShell.test.tsx`

**Interfaces:**
- Consumes: `AppHeader`; `portalApi.home` with `queryKeys.portalHome`.

- [ ] **Step 1: Write the failing tests** (mock `@/api` as `PortalHomePage.test.tsx` does; set the user's `full_name` to `Sam Tenant` in the auth store)

```tsx
it('names the organisation and greets the tenant', async () => {
  home.mockResolvedValue({ organization_name: 'Example Properties' } as never)
  renderShell()
  expect(await screen.findByText('Example Properties')).toBeTruthy()
  expect(screen.getByText('Hello, Sam')).toBeTruthy()
})
it('still renders header and tabs when home fails', async () => {
  home.mockRejectedValue(new Error('offline'))
  renderShell()
  expect(await screen.findByText('Tenant portal')).toBeTruthy()
  for (const tab of ['Home', 'Payments', 'Documents', 'Requests', 'Signature'])
    expect(screen.getByRole('link', { name: tab })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Log out' })).toBeTruthy()
})
```

- [ ] **Step 2:** Run the file. Expected: FAIL, organisation name not found.
- [ ] **Step 3:** Use `AppHeader` with `title={home.data?.organization_name ?? 'Tenant portal'}`, keep the settings and log out controls as `actions` with 44px targets, make inactive tabs `text-slate-500`, and centre the content at `max-w-lg`.
- [ ] **Step 4:** Run `npx vitest run`. Expected: pass.

### Task 5: Tenant home

**Files:**
- Modify: `src/features/portal/PortalHomePage.tsx`, `src/features/portal/PortalHomePage.test.tsx`, `src/test/ui-standard.test.ts`

**Interfaces:**
- Consumes: `HeadlinePanel`, `ListRow`, `invoiceDisplayStatus`.

Panel: label `Balance due` when owing, else `Your balance`; badge `Overdue`, `Due` or `Paid up`; detail keeps today's exact wording (`Overdue since 10 Oct 2026`, `Due 10 Dec 2026`, `You are fully paid up`). The existing payment buttons and the "pay the way you normally do" sentence move inside the panel unchanged in behaviour. Invoice rows: title is the month and year of `period_start`, subtitle `reference · due date` (plus `balance KES …` when part paid), value the total.

- [ ] **Step 1: Add failing tests** to the existing file (keep its three date tests; make `renderOwing` accept a balance)

```tsx
it('shows an overdue badge on a late balance', async () => {
  renderOwing('2026-10-10')
  expect(await screen.findByText('Balance due')).toBeTruthy()
  expect(screen.getByText('Overdue')).toBeTruthy()
})
it('never calls a cleared balance overdue', async () => {
  renderOwing('2026-10-10', '0.00')
  expect(await screen.findByText('Paid up')).toBeTruthy()
  expect(screen.queryByText(/overdue/i)).toBeNull()
})
it('names each invoice by month with its status', async () => {
  vi.mocked(portalApi.invoices).mockResolvedValue([{ id: 'i1', reference_code: 'INV-1', status: 'pending',
    period_start: '2026-10-01', due_date: '2026-10-10', total: '8000.00', balance: '8000.00' }] as never)
  renderOwing('2026-10-10')
  expect(await screen.findByText('October 2026')).toBeTruthy()
  expect(screen.getAllByText('Overdue').length).toBe(2)
})
```

- [ ] **Step 2:** Run the file. Expected: the three new tests FAIL.
- [ ] **Step 3:** Rebuild the screen on the shared pieces. Dialogs keep their behaviour.
- [ ] **Step 4:** Run `npx vitest run`. Expected: all pass, including the original three.

### Task 6: Payments and documents

**Files:**
- Modify: `src/features/portal/PortalPages.tsx` (`PortalPaymentsPage`, `PortalDocumentsPage`)
- Test: `src/features/portal/PortalPages.test.tsx`

**Interfaces:**
- Consumes: `ListRow`, `PageHeader`.

- [ ] **Step 1: Write the failing tests**

```tsx
it('lists a payment with amount, status and receipt', async () => {
  vi.mocked(portalApi.payments).mockResolvedValue([{ id: 'p1', amount: '8000.00', method: 'mpesa',
    status: 'confirmed', mpesa_receipt: 'ABC123', paid_at: '2026-10-08T09:00:00Z',
    created_at: '2026-10-08T09:00:00Z', receipt_url: 'https://example.com/r.pdf' }] as never)
  renderPage(<PortalPaymentsPage />)
  expect(await screen.findByRole('heading', { level: 1, name: 'Payment history' })).toBeTruthy()
  expect(await screen.findByText('KES 8,000.00')).toBeTruthy()
  expect(screen.getByRole('link', { name: /receipt/i }).getAttribute('href')).toBe('https://example.com/r.pdf')
})
it('links each document', async () => {
  vi.mocked(portalApi.documents).mockResolvedValue([{ id: 'd1', category: 'lease', filename: 'Lease.pdf',
    url: 'https://example.com/lease.pdf', created_at: '2026-01-01T00:00:00Z' }] as never)
  renderPage(<PortalDocumentsPage />)
  expect((await screen.findByRole('link', { name: /Lease\.pdf/ })).getAttribute('href')).toBe('https://example.com/lease.pdf')
})
```

- [ ] **Step 2:** Run the file. These pin today's behaviour, so expected: PASS before the change. If one fails, fix the test first.
- [ ] **Step 3:** Rebuild both screens with `PageHeader` and `ListRow`.
- [ ] **Step 4:** Run the file again. Expected: PASS.

### Task 7: Requests, signature and privacy

**Files:**
- Modify: `src/features/portal/PortalPages.tsx`, `src/features/portal/PortalPages.test.tsx`, `src/test/ui-standard.test.ts` (add `PortalPages.tsx`)

**Interfaces:**
- Consumes: `PageHeader` (`actions` holds the Report button).

- [ ] **Step 1: Write the failing tests**

```tsx
it('puts Report in the page header', async () => {
  vi.mocked(portalApi.maintenance).mockResolvedValue([])
  renderPage(<PortalMaintenancePage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Maintenance' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Report' })).toBeTruthy()
})
it('names the remove signature button', async () => {
  vi.mocked(portalApi.getSignature).mockResolvedValue({ signature: 'data:image/png;base64,AAAA' } as never)
  renderPage(<PortalSignaturePage />)
  expect(await screen.findByRole('button', { name: 'Remove signature' })).toBeTruthy()
})
```

Adding `PortalPages.tsx` to `CONVERTED` also fails until its faint text is gone.

- [ ] **Step 2:** Run the two test files. Expected: FAIL on the signature button name and the faint text.
- [ ] **Step 3:** Use `PageHeader` on all three screens, `grid-cols-1 sm:grid-cols-2` in the report form, unreached progress steps in `text-slate-500` (the bar colour carries progress), and `aria-label="Remove signature"`. Mock `SignaturePad` in the test if jsdom lacks canvas.
- [ ] **Step 4:** Run `npx vitest run && npx tsc -b && npx oxlint && npm run build`. Expected: all pass.

### Task 8: Check on real screen sizes

**Files:**
- Create: `e2e/tenant-portal.spec.ts`

No backend is needed: the spec answers `**/api/v1/**` itself with `page.route`, and seeds `localStorage['rentflow-auth']` as `{"state":{"accessToken":<unsigned token with a future exp>,"refreshToken":"x","user":{"role":"tenant","full_name":"Sam Tenant"},"organization":null},"version":0}`. Mocked data uses the long name `Example Properties and Facilities Management Limited` and balance `1250000.00`.

- [ ] **Step 1: Write the spec**: for widths 320, 375 and 1280, visit `/portal`, `/portal/payments`, `/portal/documents`, `/portal/maintenance`, `/portal/signature`, `/portal/privacy`; assert `document.body.scrollWidth <= width`; on `/portal` assert `KES 1,250,000.00` and the Log out button are in the viewport; save a screenshot per page and width to `test-results/screens/`. Run one case with `colorScheme: 'dark'` and assert the `html` element has no `dark` class.
- [ ] **Step 2:** Run `npx playwright test e2e/tenant-portal.spec.ts`. Expected: PASS.
- [ ] **Step 3:** Look at every screenshot against the approved drawing and fix what is wrong.
- [ ] **Step 4:** Run `npx vitest run && npm run build`, then send Kelvin the screenshots. Round 3 (caretaker) is planned only after Kelvin has reviewed them.

## Later rounds

Caretaker, office, public and admin screens, responsive tables and moving chart colours into tokens each get their own plan after the previous round is reviewed.

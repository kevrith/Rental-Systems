/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * Guards for the interface standard
 * (docs/superpowers/specs/2026-11-28-professional-ui-design.md). These read the
 * source, because the thing being protected is what the code is allowed to say.
 */

const sources = import.meta.glob(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

// Read from disk: Vitest replaces CSS imports with an empty string.
const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

describe('light only', () => {
  it('has no theme switch or theme store', () => {
    const users = Object.entries(sources).filter(([, text]) => /ThemeToggle|useThemeStore/.test(text))

    expect(users.map(([path]) => path)).toEqual([])
  })

  it('keeps dark classes tied to a class nothing sets', () => {
    // Without this line Tailwind's `dark:` utilities would follow the device.
    expect(css).toContain('@custom-variant dark (&:where(.dark, .dark *));')

    const setters = Object.entries(sources).filter(([, text]) =>
      /classList\.(add|toggle)\(\s*'dark'/.test(text),
    )
    expect(setters.map(([path]) => path)).toEqual([])
  })
})

/** Files already brought up to the standard. Each round of the redesign adds to it. */
const CONVERTED = [
  '../components/ui/index.tsx',
  '../components/ui/layout.tsx',
  '../components/PageHeader.tsx',
  '../features/portal/PortalShell.tsx',
  '../features/portal/PortalHomePage.tsx',
  '../features/portal/PortalPages.tsx',
  '../components/layout/AdminShell.tsx',
  '../features/internal/AdminPage.tsx',
  '../features/internal/AdminAccountPage.tsx',
  '../components/ViewAsBanner.tsx',
  '../features/internal/PasskeySetupPage.tsx',
]

describe('readable text', () => {
  it.each(CONVERTED)('%s uses no faint text', (path) => {
    expect(sources[path]).toBeDefined()
    // `dark:` variants are inert and `placeholder:` is not content.
    expect(sources[path].match(/(?<![:\w-])text-slate-[34]00/g)).toBeNull()
  })
})

/**
 * Search boxes and filter dropdowns have no visible label, only a placeholder
 * or the chosen value, so a screen reader has nothing to announce unless the
 * control carries its own name.
 */
const FILTER_PAGES = [
  '../features/applications/ApplicationsPage.tsx',
  '../features/arrears/ArrearsPage.tsx',
  '../features/invoices/InvoicesPage.tsx',
  '../features/maintenance/MaintenancePage.tsx',
  '../features/meters/MeterReadingsPage.tsx',
  '../features/payments/PaymentsPage.tsx',
  '../features/properties/PropertiesPage.tsx',
  '../features/tenancies/TenanciesPage.tsx',
  '../features/tenants/TenantsPage.tsx',
  '../features/units/UnitsPage.tsx',
  '../features/vendors/VendorsPage.tsx',
  '../features/visitors/VisitorLogPage.tsx',
  '../features/rentals/FleetPage.tsx',
]

/** The opening `<Select ...>` / `<Input ...>` tags, read past any `=>` inside braces. */
function controlTags(text: string): string[] {
  const tags: string[] = []
  for (const match of text.matchAll(/<(Select|Input)\b/g)) {
    let depth = 0
    let index = match.index ?? 0
    for (; index < text.length; index += 1) {
      const char = text[index]
      if (char === '{') depth += 1
      else if (char === '}') depth -= 1
      else if (char === '>' && depth === 0 && text[index - 1] !== '=') break
    }
    tags.push(text.slice(match.index, index))
  }
  return tags
}

describe('named filters', () => {
  it.each(FILTER_PAGES)('%s names every search box and filter', (path) => {
    expect(sources[path]).toBeDefined()
    // The filter bar's controls: width set by the caller, or the padded search box.
    const filters = controlTags(sources[path]).filter((tag) => /w-auto|pl-9/.test(tag))
    const unnamed = filters.filter((tag) => !tag.includes('aria-label'))

    expect(unnamed.map((tag) => tag.replace(/\s+/g, ' ').slice(0, 80))).toEqual([])
  })
})

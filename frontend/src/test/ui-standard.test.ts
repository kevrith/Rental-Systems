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

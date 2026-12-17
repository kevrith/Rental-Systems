import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.tsx$/.test(name) && !/\.test\./.test(name) ? [path] : []
  })
}

describe('colour classes', () => {
  // The theme's green is `money`. A `success-*` class matches nothing, so the
  // icon, dot or bar it styles is simply invisible.
  it('never uses a green the theme does not define', () => {
    const offenders = sourceFiles(join(__dirname, '..')).filter((file) =>
      /\b(?:bg|text|border|ring|fill|stroke)-success-\d/.test(readFileSync(file, 'utf8')),
    )
    expect(offenders).toEqual([])
  })
})

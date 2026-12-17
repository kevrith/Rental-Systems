/**
 * Name generation and row checks for the "Set up units" screen. Pure on purpose:
 * the server only ever sees the final names, so none of this needs a request.
 */

export const UNIT_TYPES = [
  'Bedsitter',
  'Single room',
  'Studio',
  '1 bedroom',
  '2 bedroom',
  '3 bedroom',
  '4 bedroom',
  'Maisonette',
  'Bungalow',
  'Shop',
  'Office',
  'Godown',
  'Stall',
]

export type SetupRow = {
  key: string
  unit_number: string
  unit_type: string
  bedrooms: string
  bathrooms: string
  monthly_rent: string
  deposit_amount: string
}

export type NamePattern =
  | { kind: 'number'; prefix: string; start: number; padding: number; count: number }
  | { kind: 'letters'; prefix: string; start: string; count: number }

const ALPHABET_SIZE = 26
const CODE_A = 'A'.charCodeAt(0)

/** 0 is A, 25 is Z, 26 is AA: spreadsheet-style letters, with no zero digit. */
export function letterName(index: number): string {
  let rest = index
  let name = ''
  do {
    name = String.fromCharCode(CODE_A + (rest % ALPHABET_SIZE)) + name
    rest = Math.floor(rest / ALPHABET_SIZE) - 1
  } while (rest >= 0)
  return name
}

/** The inverse of `letterName`, or null when the text is not letters A to Z. */
function letterIndex(name: string): number | null {
  if (!/^[A-Z]+$/.test(name)) return null
  let index = 0
  for (const char of name) {
    index = index * ALPHABET_SIZE + (char.charCodeAt(0) - CODE_A + 1)
  }
  return index - 1
}

export function generateNames(pattern: NamePattern): string[] {
  const count = Math.max(0, Math.floor(pattern.count))
  if (pattern.kind === 'number') {
    return Array.from({ length: count }, (_, offset) => {
      const text = String(pattern.start + offset)
      return `${pattern.prefix}${pattern.padding ? text.padStart(pattern.padding, '0') : text}`
    })
  }
  const first = letterIndex(pattern.start.trim().toUpperCase())
  if (first === null) return []
  return Array.from({ length: count }, (_, offset) => `${pattern.prefix}${letterName(first + offset)}`)
}

/** Keys of the rows from the one named `from` to the one named `to`, inclusive. */
export function selectRange(rows: SetupRow[], from: string, to: string): string[] {
  const start = rows.findIndex((row) => row.unit_number.trim() === from.trim())
  const end = rows.findIndex((row) => row.unit_number.trim() === to.trim())
  if (start === -1 || end === -1 || start > end) return []
  return rows.slice(start, end + 1).map((row) => row.key)
}

function rentIsValid(rent: string): boolean {
  if (rent.trim() === '') return false
  const value = Number(rent)
  return Number.isFinite(value) && value >= 0
}

/** One message per problem row, keyed by the row's `key`. A valid row is absent. */
export function rowProblems(rows: SetupRow[], existing: string[]): Map<string, string> {
  const counts = new Map<string, number>()
  for (const row of rows) {
    const name = row.unit_number.trim()
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const taken = new Set(existing)

  const problems = new Map<string, string>()
  for (const row of rows) {
    const name = row.unit_number.trim()
    if (name === '') problems.set(row.key, 'Needs a name')
    else if ((counts.get(name) ?? 0) > 1) problems.set(row.key, 'Repeated in this list')
    else if (taken.has(name)) problems.set(row.key, 'Already used on this property')
    else if (!rentIsValid(row.monthly_rent)) problems.set(row.key, 'Needs a rent')
  }
  return problems
}

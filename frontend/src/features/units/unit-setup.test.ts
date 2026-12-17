import { describe, expect, it } from 'vitest'

import {
  generateNames,
  letterName,
  rowProblems,
  selectRange,
  UNIT_TYPES,
  type SetupRow,
} from './unit-setup'

function row(key: string, name: string, rent = '8000'): SetupRow {
  return {
    key,
    unit_number: name,
    unit_type: '',
    bedrooms: '',
    bathrooms: '',
    monthly_rent: rent,
    deposit_amount: '',
  }
}

describe('letterName', () => {
  it.each([
    [0, 'A'],
    [25, 'Z'],
    [26, 'AA'],
    [27, 'AB'],
    [51, 'AZ'],
    [52, 'BA'],
    [701, 'ZZ'],
    [702, 'AAA'],
  ])('index %i is %s', (index, expected) => {
    expect(letterName(index)).toBe(expected)
  })
})

describe('generateNames', () => {
  it('pads numbers after a prefix', () => {
    expect(generateNames({ kind: 'number', prefix: 'A', start: 1, padding: 2, count: 3 })).toEqual([
      'A01',
      'A02',
      'A03',
    ])
  })

  it('makes plain numbers when there is no prefix', () => {
    expect(generateNames({ kind: 'number', prefix: '', start: 1, padding: 0, count: 4 })).toEqual([
      '1',
      '2',
      '3',
      '4',
    ])
  })

  it('does not truncate a number wider than the padding', () => {
    expect(generateNames({ kind: 'number', prefix: '', start: 99, padding: 2, count: 3 })).toEqual([
      '99',
      '100',
      '101',
    ])
  })

  it('runs letters on past Z', () => {
    expect(generateNames({ kind: 'letters', prefix: '', start: 'Y', count: 4 })).toEqual([
      'Y',
      'Z',
      'AA',
      'AB',
    ])
  })

  it('puts a prefix before each letter name', () => {
    expect(generateNames({ kind: 'letters', prefix: 'Block ', start: 'A', count: 2 })).toEqual([
      'Block A',
      'Block B',
    ])
  })

  it('makes nothing from a start that is not letters', () => {
    expect(generateNames({ kind: 'letters', prefix: '', start: '1', count: 3 })).toEqual([])
  })
})

describe('selectRange', () => {
  const rows = ['A01', 'A02', 'A03', 'A04', 'A05'].map((name, index) => row(`k${index}`, name))

  it('selects from the first name to the second, inclusive and in table order', () => {
    expect(selectRange(rows, 'A01', 'A03')).toEqual(['k0', 'k1', 'k2'])
  })

  it('selects nothing when the start comes after the end', () => {
    expect(selectRange(rows, 'A03', 'A01')).toEqual([])
  })

  it('selects nothing when a name is not in the table', () => {
    expect(selectRange(rows, 'A01', 'Z99')).toEqual([])
    expect(selectRange(rows, 'Z99', 'A02')).toEqual([])
  })

  it('compares names after trimming', () => {
    expect(selectRange(rows, ' A02 ', 'A03 ')).toEqual(['k1', 'k2'])
  })
})

describe('rowProblems', () => {
  it('flags a blank name', () => {
    const problems = rowProblems([row('a', '  ')], [])
    expect(problems.get('a')).toBe('Needs a name')
  })

  it('flags every row of a repeated name, comparing trimmed', () => {
    const problems = rowProblems([row('a', 'A01'), row('b', ' A01 '), row('c', 'A02')], [])
    expect(problems.get('a')).toBe('Repeated in this list')
    expect(problems.get('b')).toBe('Repeated in this list')
    expect(problems.has('c')).toBe(false)
  })

  it('flags a name already used on the property', () => {
    const problems = rowProblems([row('a', 'A01')], ['A01'])
    expect(problems.get('a')).toBe('Already used on this property')
  })

  it.each(['', 'abc', '-5'])('flags a rent of %j', (rent) => {
    expect(rowProblems([row('a', 'A01', rent)], []).get('a')).toBe('Needs a rent')
  })

  it('accepts a rent of zero', () => {
    expect(rowProblems([row('a', 'A01', '0')], []).size).toBe(0)
  })

  it('reports a blank name before anything else', () => {
    expect(rowProblems([row('a', '', '')], []).get('a')).toBe('Needs a name')
  })
})

describe('UNIT_TYPES', () => {
  it('lists the types the unit form offers', () => {
    expect(UNIT_TYPES).toContain('Bedsitter')
    expect(UNIT_TYPES).toContain('2 bedroom')
  })
})

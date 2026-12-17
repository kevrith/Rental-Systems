import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, Info, Plus, Trash2 } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { customerSuccessApi, propertiesApi, unitsApi } from '@/api'
import { ExtraUnitsNotice } from '@/components/ExtraUnitsNotice'
import { PageHeader } from '@/components/PageHeader'
import {
  Alert,
  Button,
  Card,
  CardBody,
  CardHeader,
  CardTitle,
  Field,
  Input,
  PageLoader,
  Select,
  Table,
  Td,
  Th,
} from '@/components/ui'
import { errorMessage, kes } from '@/lib/format'
import { queryKeys } from '@/lib/query-client'

import {
  generateNames,
  rowProblems,
  selectRange,
  UNIT_TYPES,
  type NamePattern,
  type SetupRow,
} from './unit-setup'

const MAX_UNITS = 500

function toNumberOrNull(value: string): number | null {
  if (!value.trim()) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

type RowField = 'unit_number' | 'unit_type' | 'bedrooms' | 'bathrooms' | 'monthly_rent' | 'deposit_amount'

/** Set up a property's units in one sitting: names first, then a type and rent on each row. */
export function UnitSetupPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const nextKey = useRef(0)

  const [propertyId, setPropertyId] = useState(params.get('property_id') ?? '')
  const [rows, setRows] = useState<SetupRow[]>([])
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [serverError, setServerError] = useState<string | null>(null)

  // Generator
  const [style, setStyle] = useState<'number' | 'letters'>('number')
  const [prefix, setPrefix] = useState('A')
  const [startNumber, setStartNumber] = useState('1')
  const [padding, setPadding] = useState('2')
  const [startLetter, setStartLetter] = useState('A')
  const [count, setCount] = useState('6')

  // Apply to rows
  const [rangeFrom, setRangeFrom] = useState('')
  const [rangeTo, setRangeTo] = useState('')
  const [apply, setApply] = useState({
    unit_type: '',
    bedrooms: '',
    bathrooms: '',
    monthly_rent: '',
    deposit_amount: '',
  })
  const [applyNote, setApplyNote] = useState<string | null>(null)

  const properties = useQuery({
    queryKey: queryKeys.properties({ forSetup: true }),
    queryFn: () => propertiesApi.list(),
  })

  // Archived units keep their names, so they count as taken.
  const existing = useQuery({
    queryKey: queryKeys.units({ setupNamesFor: propertyId }),
    queryFn: () => propertiesApi.units(propertyId, { include_archived: true }),
    enabled: Boolean(propertyId),
  })
  const existingNames = useMemo(
    () => existing.data?.map((unit) => unit.unit_number) ?? [],
    [existing.data],
  )

  // Capped one past the ceiling, so an oversized request is still seen as oversized.
  const wanted = Math.min(Number(count) || 0, MAX_UNITS + 1)
  const pattern: NamePattern =
    style === 'number'
      ? {
          kind: 'number',
          prefix,
          start: Number(startNumber) || 0,
          padding: Number(padding) || 0,
          count: wanted,
        }
      : { kind: 'letters', prefix, start: startLetter, count: wanted }
  const generated = generateNames(pattern)
  const previewNames =
    generated.length > 4 ? [...generated.slice(0, 3), '…', generated[generated.length - 1]] : generated

  const problems = useMemo(() => rowProblems(rows, existingNames), [rows, existingNames])
  const canAdd = generated.length > 0 && rows.length + generated.length <= MAX_UNITS

  /** The default prefix "A" would turn letter names into AA, AB, AC, so letters start clean. */
  function changeStyle(next: 'number' | 'letters') {
    setStyle(next)
    if (next === 'letters' && prefix === 'A') setPrefix('')
  }

  function addNames() {
    const fresh = generated.map<SetupRow>((name) => ({
      key: `row-${nextKey.current++}`,
      unit_number: name,
      unit_type: '',
      bedrooms: '',
      bathrooms: '',
      monthly_rent: '',
      deposit_amount: '',
    }))
    setRows((current) => [...current, ...fresh])
    setApplyNote(null)
  }

  function changeRow(key: string, field: RowField, value: string) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, [field]: value } : row)))
  }

  function removeRow(key: string) {
    setRows((current) => current.filter((row) => row.key !== key))
    setTicked((current) => {
      const next = new Set(current)
      next.delete(key)
      return next
    })
  }

  function toggleTick(key: string) {
    setTicked((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function applyToRows() {
    const rangeGiven = rangeFrom.trim() !== '' || rangeTo.trim() !== ''
    const inRange = rangeGiven ? selectRange(rows, rangeFrom, rangeTo) : []
    const targets = new Set([...inRange, ...ticked])

    if (rangeGiven && inRange.length === 0 && ticked.size === 0) {
      setApplyNote('No rows match that range')
      return
    }
    if (targets.size === 0) {
      setApplyNote('Give a range of names, or tick some rows, first')
      return
    }
    const filled = Object.entries(apply).filter(([, value]) => value.trim() !== '')
    if (filled.length === 0) {
      setApplyNote('Fill in at least one value to apply')
      return
    }
    setRows((current) =>
      current.map((row) =>
        targets.has(row.key) ? { ...row, ...Object.fromEntries(filled) } : row,
      ),
    )
    setApplyNote(`Applied to ${targets.size} row${targets.size === 1 ? '' : 's'}`)
  }

  const mutation = useMutation({
    mutationFn: () =>
      unitsApi.bulkCreateMixed({
        property_id: propertyId,
        units: rows.map((row) => ({
          unit_number: row.unit_number.trim(),
          unit_type: row.unit_type.trim() || null,
          bedrooms: toNumberOrNull(row.bedrooms),
          bathrooms: toNumberOrNull(row.bathrooms),
          monthly_rent: row.monthly_rent,
          deposit_amount: row.deposit_amount.trim() || '0',
        })),
      }),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ['units'] })
      await queryClient.invalidateQueries({ queryKey: ['properties'] })
      await queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      void customerSuccessApi
        .markOnboardingStep('added_units')
        .then(() => queryClient.invalidateQueries({ queryKey: queryKeys.onboarding }))
      navigate(`/properties/${propertyId}`, { state: { message: `${result.created} units created` } })
    },
    onError: (error) => setServerError(errorMessage(error)),
  })

  const totalRent = rows.reduce((sum, row) => sum + (Number(row.monthly_rent) || 0), 0)
  const canSave = rows.length > 0 && problems.size === 0 && Boolean(propertyId)

  if (properties.isLoading) return <PageLoader />

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Set up units"
        description="Add the names first, then give each unit its type and rent. Works for any naming style."
        backTo="/units"
      />

      <div className="space-y-5">
        <Card>
          <CardHeader>
            <CardTitle>1. Add names</CardTitle>
          </CardHeader>
          <CardBody className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Field label="Property" required className="sm:col-span-3">
              <Select value={propertyId} onChange={(event) => setPropertyId(event.target.value)}>
                <option value="">Choose a property</option>
                {properties.data?.map((property) => (
                  <option key={property.id} value={property.id}>
                    {property.name}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Naming style">
              <Select value={style} onChange={(event) => changeStyle(event.target.value as 'number' | 'letters')}>
                <option value="number">Prefix and number (A01, A02… or 1, 2…)</option>
                <option value="letters">Letters (A, B… Z, AA…)</option>
              </Select>
            </Field>
            <Field label="Prefix" hint="Optional. Leave empty for plain numbers or letters.">
              <Input value={prefix} onChange={(event) => setPrefix(event.target.value)} />
            </Field>
            <Field label="How many names">
              <Input
                type="number"
                min="1"
                max={MAX_UNITS}
                value={count}
                onChange={(event) => setCount(event.target.value)}
              />
            </Field>

            {style === 'number' ? (
              <>
                <Field label="Start number">
                  <Input
                    type="number"
                    min="0"
                    value={startNumber}
                    onChange={(event) => setStartNumber(event.target.value)}
                  />
                </Field>
                <Field label="Zero padding" hint="2 gives 01, 3 gives 001. Use 0 for none.">
                  <Input
                    type="number"
                    min="0"
                    max="6"
                    value={padding}
                    onChange={(event) => setPadding(event.target.value)}
                  />
                </Field>
              </>
            ) : (
              <Field label="Start letter" hint="Letters only, e.g. A or AA.">
                <Input value={startLetter} onChange={(event) => setStartLetter(event.target.value)} />
              </Field>
            )}

            <div className="flex flex-wrap items-center gap-1.5 sm:col-span-3">
              <span className="text-sm font-medium text-slate-700">Preview</span>
              {previewNames.map((name, index) => (
                <span
                  key={`${name}-${index}`}
                  className="rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-xs text-slate-700"
                >
                  {name}
                </span>
              ))}
              {generated.length === 0 && (
                <span className="text-sm text-slate-500">Nothing to add with these settings</span>
              )}
            </div>

            <div className="sm:col-span-3">
              <Button type="button" variant="outline" icon={<Plus className="h-4 w-4" />} disabled={!canAdd} onClick={addNames}>
                Add names
              </Button>
              {rows.length + generated.length > MAX_UNITS && (
                <p className="mt-2 text-sm text-danger-700">
                  A property can take {MAX_UNITS} units in one go.
                </p>
              )}
            </div>
          </CardBody>
        </Card>

        {rows.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle>2. Apply a type and rent to several rows</CardTitle>
              <span className="text-xs text-slate-500">Only the boxes you fill in are applied</span>
            </CardHeader>
            <CardBody className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Field label="From name" hint="e.g. A01">
                <Input value={rangeFrom} onChange={(event) => setRangeFrom(event.target.value)} />
              </Field>
              <Field label="To name" hint="e.g. A06">
                <Input value={rangeTo} onChange={(event) => setRangeTo(event.target.value)} />
              </Field>
              <p className="col-span-2 self-center text-sm text-slate-500">
                A range, plus any rows you tick in the table below.
              </p>
              <Field label="Type">
                <Input
                  list="unit-types"
                  value={apply.unit_type}
                  onChange={(event) => setApply({ ...apply, unit_type: event.target.value })}
                />
              </Field>
              <Field label="Bedrooms">
                <Input
                  type="number"
                  min="0"
                  value={apply.bedrooms}
                  onChange={(event) => setApply({ ...apply, bedrooms: event.target.value })}
                />
              </Field>
              <Field label="Bathrooms">
                <Input
                  type="number"
                  min="0"
                  value={apply.bathrooms}
                  onChange={(event) => setApply({ ...apply, bathrooms: event.target.value })}
                />
              </Field>
              <Field label="Monthly rent (KES)">
                <Input
                  type="number"
                  min="0"
                  step="0.01"
                  value={apply.monthly_rent}
                  onChange={(event) => setApply({ ...apply, monthly_rent: event.target.value })}
                />
              </Field>
              <Field label="Deposit (KES)">
                <Input
                  type="number"
                  min="0"
                  step="0.01"
                  value={apply.deposit_amount}
                  onChange={(event) => setApply({ ...apply, deposit_amount: event.target.value })}
                />
              </Field>
              <div className="col-span-2 flex items-end gap-3">
                <Button type="button" variant="outline" onClick={applyToRows}>
                  Apply to rows
                </Button>
                {applyNote && (
                  <span role="status" className="text-sm text-slate-600">
                    {applyNote}
                  </span>
                )}
              </div>
            </CardBody>
          </Card>
        )}

        {rows.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle>3. Check the units</CardTitle>
              <span className="text-xs text-slate-500">{rows.length} in the list</span>
            </CardHeader>
            <Table>
              <thead>
                <tr>
                  <Th className="w-10" />
                  <Th>Name</Th>
                  <Th>Type</Th>
                  <Th>Bedrooms</Th>
                  <Th>Bathrooms</Th>
                  <Th>Rent (KES)</Th>
                  <Th>Deposit (KES)</Th>
                  <Th className="w-12" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => {
                  const number = index + 1
                  const problem = problems.get(row.key)
                  return (
                    <tr key={row.key}>
                      <Td>
                        <input
                          type="checkbox"
                          className="h-4 w-4"
                          aria-label={`Select row ${number}`}
                          checked={ticked.has(row.key)}
                          onChange={() => toggleTick(row.key)}
                        />
                      </Td>
                      <Td>
                        <Input
                          className="min-w-28"
                          aria-label={`Name of row ${number}`}
                          invalid={Boolean(problem) && problem !== 'Needs a rent'}
                          value={row.unit_number}
                          onChange={(event) => changeRow(row.key, 'unit_number', event.target.value)}
                        />
                        {problem && (
                          <p className="mt-1 text-xs text-danger-700">{problem}</p>
                        )}
                      </Td>
                      <Td>
                        <Input
                          className="min-w-32"
                          list="unit-types"
                          aria-label={`Type of row ${number}`}
                          value={row.unit_type}
                          onChange={(event) => changeRow(row.key, 'unit_type', event.target.value)}
                        />
                      </Td>
                      <Td>
                        <Input
                          className="min-w-20"
                          type="number"
                          min="0"
                          aria-label={`Bedrooms of row ${number}`}
                          value={row.bedrooms}
                          onChange={(event) => changeRow(row.key, 'bedrooms', event.target.value)}
                        />
                      </Td>
                      <Td>
                        <Input
                          className="min-w-20"
                          type="number"
                          min="0"
                          aria-label={`Bathrooms of row ${number}`}
                          value={row.bathrooms}
                          onChange={(event) => changeRow(row.key, 'bathrooms', event.target.value)}
                        />
                      </Td>
                      <Td>
                        <Input
                          className="min-w-28"
                          type="number"
                          min="0"
                          step="0.01"
                          aria-label={`Rent of row ${number}`}
                          invalid={problem === 'Needs a rent'}
                          value={row.monthly_rent}
                          onChange={(event) => changeRow(row.key, 'monthly_rent', event.target.value)}
                        />
                      </Td>
                      <Td>
                        <Input
                          className="min-w-28"
                          type="number"
                          min="0"
                          step="0.01"
                          aria-label={`Deposit of row ${number}`}
                          value={row.deposit_amount}
                          onChange={(event) => changeRow(row.key, 'deposit_amount', event.target.value)}
                        />
                      </Td>
                      <Td>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          aria-label={`Remove row ${number}`}
                          onClick={() => removeRow(row.key)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </Td>
                    </tr>
                  )
                })}
              </tbody>
            </Table>
          </Card>
        )}

        <datalist id="unit-types">
          {UNIT_TYPES.map((type) => (
            <option key={type} value={type} />
          ))}
        </datalist>

        {totalRent > 0 && (
          <Alert tone="info" icon={<Info className="h-4 w-4" />}>
            {rows.length} units add <strong>{kes(totalRent)}</strong> of monthly rent potential.
          </Alert>
        )}

        {serverError && (
          <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
            {serverError}
          </Alert>
        )}

        <ExtraUnitsNotice adding={rows.length} />

        <div className="flex items-center justify-end gap-3">
          {problems.size > 0 && (
            <span role="status" className="text-sm text-danger-700">
              {problems.size} row{problems.size === 1 ? '' : 's'} need{problems.size === 1 ? 's' : ''} attention
            </span>
          )}
          <Button type="button" variant="ghost" onClick={() => navigate(-1)}>
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!canSave}
            loading={mutation.isPending}
            onClick={() => {
              setServerError(null)
              mutation.mutate()
            }}
          >
            Create {rows.length} unit{rows.length === 1 ? '' : 's'}
          </Button>
        </div>
      </div>
    </div>
  )
}

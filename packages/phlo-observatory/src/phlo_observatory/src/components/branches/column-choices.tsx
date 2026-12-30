/** Which branch's columns a merge takes, for the tables that changed on both of them. */
import * as React from 'react'
import { decideColumns, getBranchSchemaDiff } from '@/lib/data/api/branches'
import { useRead } from '@/lib/use-read'
import { are, errorWords, listed } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { OptionCard, RadioGroup } from '@/components/ui/checkbox'
import { Labelled } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import type {
  BranchRef,
  BranchSchemaComparison,
  ColumnSides,
} from '@/lib/data/api/branches'

type Column = BranchSchemaComparison['columns'][number]
type Side = ColumnSides[string]
type Sides = { source: BranchRef; target: BranchRef }

function ColumnChoice({
  column,
  choice,
  source,
  target,
  onChange,
}: Sides & {
  column: Column
  choice?: Side
  onChange: (side: Side) => void
}) {
  const sides = [
    { side: 'target', of: target },
    { side: 'source', of: source },
  ] as const
  return (
    <fieldset className="m-0 overflow-hidden rounded-lg border border-line p-0">
      <legend className="sr-only">
        Choose the definition of {column.name}
      </legend>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-raised px-2.5 py-1">
        <span className="font-mono text-[13px]">{column.name}</span>
        {choice ? null : <Badge variant="warn">Choose one</Badge>}
      </div>
      <RadioGroup
        aria-label={`The definition of ${column.name}`}
        className="grid gap-1.5 p-1.5 sm:grid-cols-2"
        value={choice ?? ''}
        onValueChange={(side) => onChange(side as Side)}
      >
        {sides.map(({ side, of }) => {
          const field = column[side]
          return (
            <OptionCard
              key={side}
              value={side}
              title={`As in ${of.name}`}
              hint={
                field ? (
                  <>
                    <span className="block font-mono [overflow-wrap:anywhere]">
                      {field.name} {field.type}
                    </span>
                    {field.required ? 'Always filled in.' : 'Can be empty.'}
                    {field.doc ? ` ${field.doc}` : ''}
                  </>
                ) : (
                  'It doesn’t have this column.'
                )
              }
            />
          )
        })}
      </RadioGroup>
    </fieldset>
  )
}

export function ColumnChoices({
  branch: source,
  target,
  tables,
  onDecided,
}: {
  branch: BranchRef
  target: BranchRef
  tables: Array<string>
  /** Everything is chosen, so the merge can be tried again. */
  onDecided: () => void
}) {
  const { env } = source
  const between = {
    env,
    branch: source.name,
    target: target.name,
    sourceHash: source.hash,
    targetHash: target.hash,
  }
  const [chosen, setChosen] = React.useState<Record<string, ColumnSides>>({})
  const [reason, setReason] = React.useState('')
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const read = useRead(
    ['columns of both', env, source.hash, target.hash, ...tables],
    () =>
      Promise.all(
        tables.map((tableKey) =>
          getBranchSchemaDiff({ data: { ...between, tableKey } }),
        ),
      ),
  )
  const compared = read.value ?? []
  /** Both branches loaded rows there, and a choice of columns can't settle that. */
  const loaded = compared.filter(
    ({ columns, same_rows: same }) => !same || !columns.length,
  )
  const complete =
    compared.length > 0 &&
    !loaded.length &&
    compared.every(({ table_key: table, columns }) =>
      columns.every(({ name }) => chosen[table]?.[name]),
    )

  async function keep() {
    setSaving(true)
    setError(undefined)
    try {
      for (const { table_key: tableKey } of compared)
        await decideColumns({
          data: {
            ...between,
            tableKey,
            columns: chosen[tableKey],
            reason: reason.trim(),
            confirmed: true,
            idempotencyKey: crypto.randomUUID(),
          },
        })
      onDecided()
    } catch (caught) {
      setError(errorWords(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Ready read={read} lines={4}>
      {() =>
        loaded.length ? (
          <Said tone="warn">
            Both branches have loaded rows into{' '}
            {listed(loaded.map(({ table_key: table }) => table))} since they
            split, and phlo can’t bring those together. Make a new branch from{' '}
            {target.name}, and change and load the{' '}
            {are(loaded.length, 'table', 'tables')} there.
          </Said>
        ) : (
          <fieldset
            disabled={saving}
            className="m-0 flex min-w-0 flex-col gap-2.5 border-0 p-0"
          >
            <legend className="sr-only">Whose columns the merge takes</legend>
            <Said>
              Choose which columns the merge takes. That counts until either
              branch changes.
            </Said>
            {compared.map(({ table_key: table, columns }) => (
              <React.Fragment key={table}>
                <Mono className="text-[13px]">{table}</Mono>
                {columns.map((column) => (
                  <ColumnChoice
                    key={column.name}
                    column={column}
                    source={source}
                    target={target}
                    choice={chosen[table]?.[column.name]}
                    onChange={(side) =>
                      setChosen((all) => ({
                        ...all,
                        [table]: { ...all[table], [column.name]: side },
                      }))
                    }
                  />
                ))}
              </React.Fragment>
            ))}
            <Labelled label="Why these">
              <Textarea
                maxLength={4000}
                rows={2}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            </Labelled>
            {error ? <Said tone="bad">{error}</Said> : null}
            <ActionButton
              operation="v1_branch_merge_decide"
              actionContext={{ branch_name: source.name }}
              variant="outline"
              className="self-start"
              disabled={saving || !complete || !reason.trim()}
              onClick={() => void keep()}
            >
              {saving ? 'Keeping them…' : 'Keep these and try again'}
            </ActionButton>
          </fieldset>
        )
      }
    </Ready>
  )
}

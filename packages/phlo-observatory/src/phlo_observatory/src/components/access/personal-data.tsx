/** Columns of a table that look like personal data, and what an admin decides about them. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { SqlDialog } from '@/components/access/access-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CheckLine, Checkbox } from '@/components/ui/checkbox'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import { canChange, roleName, standing } from '@/lib/access'
import {
  maybePersonalSql,
  notLabelledSql,
  notPersonalSql,
  personalSql,
  showColumnSql,
} from '@/lib/access-sql'
import { getAdminIdentity } from '@/lib/data/api/admin'
import { getPersonalDataOf } from '@/lib/data/api/personal-data'
import { useRead } from '@/lib/use-read'
import { counted, listed } from '@/lib/words'
import type { AdminAccess } from '@/lib/data/api/admin'
import type { Common } from '@/components/access/access-dialog'
import type {
  KnownColumn,
  PersonalColumn,
  PersonalData,
} from '@/lib/data/api/personal-data'
import type { Env } from '@/lib/data/types'

type Catalog = AdminAccess['roleCatalog']

type Column = { table: string; column: string }

export type PersonalAsk =
  | {
      what: 'hide'
      columns: Array<Column>
      /** From whom all personal data is hidden, or null while nothing is. */
      hiddenFrom: string | null
    }
  | { what: 'rule' }
  | { what: 'show'; column: KnownColumn }
  | { what: 'clear' | 'suggest'; table: string; columns: Array<string> }

export function PersonalDialog({
  ask,
  ...common
}: Common & { ask: PersonalAsk }) {
  if (ask.what === 'hide')
    return (
      <Hide columns={ask.columns} hiddenFrom={ask.hiddenFrom} {...common} />
    )
  if (ask.what === 'rule')
    return <Hide columns={[]} hiddenFrom={null} {...common} />
  if (ask.what === 'show') return <Show {...ask.column} {...common} />
  const { table, columns } = ask
  const it = columns.length === 1 ? 'it' : 'them'
  return ask.what === 'clear' ? (
    <SqlDialog
      title={`Say that ${columns.length === 1 ? 'this is' : 'these are'} not personal data`}
      action={`Stop suggesting ${it}`}
      doing="Saving"
      sql={notPersonalSql(table, columns)}
      {...common}
    >
      <p className="m-0">
        phlo stops suggesting to hide {listed(columns)}. Everyone who may read{' '}
        {table} keeps seeing {it}. You can take this back.
      </p>
    </SqlDialog>
  ) : (
    <SqlDialog
      title={`Look at ${listed(columns)} again`}
      action={`Suggest ${it} again`}
      doing="Saving"
      sql={maybePersonalSql(table, columns)}
      {...common}
    >
      <p className="m-0">
        phlo suggests to hide {it} again when{' '}
        {it === 'it' ? 'it looks' : 'they look'} like personal data.
      </p>
    </SqlDialog>
  )
}

function Show({
  table,
  column,
  personal,
  made_from: from,
  ...common
}: Common & KnownColumn) {
  return (
    <SqlDialog
      title={
        personal ? `Say that ${column} is not personal` : `Show ${column} again`
      }
      action={personal ? 'It is not personal' : 'Show it'}
      doing="Saving"
      sql={
        personal ? notLabelledSql(table, column) : showColumnSql(table, column)
      }
      {...common}
    >
      <p className="m-0">
        Everyone who may read {table} then sees {column} as it is.
        {personal
          ? ' So does everyone who reads a column made from it, unless that is made from other personal data too.'
          : ''}
      </p>
      {personal && from ? (
        <p className="m-0">It is made from {from}, which stays personal.</p>
      ) : null}
    </SqlDialog>
  )
}

/** Says that columns are personal. The first time, it also asks who still sees such data. */
function Hide({
  columns,
  hiddenFrom,
  ...common
}: Common & { columns: Array<Column>; hiddenFrom: string | null }) {
  const [roles, setRoles] = React.useState<Array<string>>(['admin'])
  const one = columns.length === 1
  return (
    <SqlDialog
      title={
        columns.length
          ? `Hide ${counted(columns.length, 'column')} of ${columns[0]?.table}`
          : 'Hide all personal data'
      }
      action={one ? 'Hide it' : 'Hide them'}
      doing="Hiding"
      sql={
        hiddenFrom === null && !roles.length
          ? ''
          : personalSql(columns, hiddenFrom === null ? roles : null)
      }
      {...common}
    >
      <p className="m-0">
        {columns.length
          ? `${listed(columns.map(({ column }) => column))} ${one ? 'gets' : 'get'} the label personal.`
          : 'This is for every column with the label personal.'}{' '}
        {hiddenFrom === null
          ? 'Everyone else sees nothing'
          : `It is hidden from ${hiddenFrom}. They see nothing`}{' '}
        in {one ? 'it' : 'them'}, and nothing in the columns that models make
        from {one ? 'it' : 'them'}, also under another name. The data itself
        stays as it is.
      </p>
      {hiddenFrom === null ? (
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="p-0 pb-1.5 text-[13.5px] font-medium">
            Who sees personal data
          </legend>
          <div className="grid grid-cols-2 gap-2">
            {common.catalog.items.map(({ name }) => (
              <CheckLine
                key={name}
                checked={roles.includes(name)}
                onCheckedChange={(checked) =>
                  setRoles(
                    checked === true
                      ? [...roles, name]
                      : roles.filter((role) => role !== name),
                  )
                }
              >
                {roleName(name)}
              </CheckLine>
            ))}
          </div>
          {roles.length ? (
            <span className="text-[13px] text-text-2">
              This counts for all personal data from now on.
            </span>
          ) : (
            <Said tone="bad">Choose at least one role.</Said>
          )}
        </fieldset>
      ) : null}
    </SqlDialog>
  )
}

/** The columns of one table, with what to do about those that are ticked. */
export function PersonalColumns({
  table,
  columns,
  hiddenFrom,
  can,
  canHide,
  frameless,
  onAsk,
}: {
  table: string
  columns: Array<PersonalColumn>
  hiddenFrom: string | null
  can: boolean
  canHide: boolean
  frameless?: boolean
  onAsk: (ask: PersonalAsk) => void
}) {
  // What phlo is less sure of, or cannot hide, waits for someone to tick it.
  const [ticks, setTicks] = React.useState<Record<string, boolean>>({})
  const ticked = (one: PersonalColumn) =>
    ticks[one.column] ?? (one.confidence === 'likely' && one.nameable)
  const chosen = columns.filter(ticked)
  const hides = chosen.filter(({ nameable }) => nameable)
  return (
    <DataTable
      label={`Columns of ${table} that look like personal data`}
      check="personal-columns"
      stacks
      frameless={frameless}
      rows={columns}
      rowKey={({ column }) => column}
      columns={[
        {
          key: 'pick',
          head: <span className="sr-only">Choose</span>,
          width: '36px',
          cell: (one) => (
            <Checkbox
              aria-label={one.column}
              checked={ticked(one)}
              onCheckedChange={(checked) =>
                setTicks({ ...ticks, [one.column]: checked === true })
              }
            />
          ),
        },
        {
          key: 'column',
          head: 'Column',
          kind: 'code',
          heads: true,
          width: '24%',
          title: ({ column }) => column,
          cell: ({ column }) => column,
        },
        {
          key: 'called',
          head: 'Looks like',
          width: '200px',
          cell: ({ called, confidence }) => (
            <span className="inline-flex items-center gap-2">
              {called}
              {confidence === 'maybe' ? (
                <Badge size="sm" variant="neutral">
                  Maybe
                </Badge>
              ) : null}
            </span>
          ),
        },
        {
          key: 'why',
          head: 'Why',
          wrap: true,
          phone: 'line',
          cell: ({ why, nameable }) =>
            nameable ? why : `${why} A rule cannot name this column.`,
        },
      ]}
      footer={
        <>
          <Button
            size="sm"
            disabled={!can || !canHide || !hides.length}
            onClick={() => onAsk({ what: 'hide', columns: hides, hiddenFrom })}
          >
            Hide {hides.length ? counted(hides.length, 'column') : 'columns'}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={!can || !chosen.length}
            onClick={() =>
              onAsk({
                what: 'clear',
                table,
                columns: chosen.map(({ column }) => column),
              })
            }
          >
            Not personal data
          </Button>
        </>
      }
    />
  )
}

/** What keeps someone from deciding here, if anything does. */
export function CannotDecide({
  found,
  catalog,
}: {
  found: PersonalData
  catalog: Catalog
}) {
  if (!canChange(catalog.changes))
    return (
      <Notice tone="warn" strip>
        {standing(catalog.changes)}
      </Notice>
    )
  return found.can_hide || !found.columns.length ? null : (
    <Notice tone="warn" strip>
      The query engine of this lakehouse cannot hide columns, so whoever may
      read a table sees all of it.
    </Notice>
  )
}

/** The same for the page of one table. It says nothing to people who are no admin. */
export function PersonalDataOf({ env, table }: { env: Env; table: string }) {
  const router = useRouter()
  const [ask, setAsk] = React.useState<PersonalAsk | null>(null)
  const { value, error } = useRead(['personal-data', env, table], async () => {
    const [found, access] = await Promise.all([
      getPersonalDataOf({ data: { env, table } }),
      getAdminIdentity(),
    ])
    return found && access ? { found, catalog: access.roleCatalog } : null
  })
  if (error)
    return (
      <Said tone="bad" data-check="unread">
        phlo could not look for personal data. {error}
      </Said>
    )
  if (!value?.found.columns.length) return null
  const { found, catalog } = value
  return (
    <div className="flex flex-col gap-2">
      <Heading level={3} size="label">
        This looks like personal data
      </Heading>
      <span className="text-[13px] text-muted-foreground">
        Everyone who may read the table sees{' '}
        {found.columns.length === 1 ? 'this column' : 'these columns'} as{' '}
        {found.columns.length === 1 ? 'it is' : 'they are'}. You decide whether
        to hide {found.columns.length === 1 ? 'it' : 'them'}.
      </span>
      <CannotDecide found={found} catalog={catalog} />
      <PersonalColumns
        table={table}
        columns={found.columns}
        hiddenFrom={found.hidden_from}
        can={canChange(catalog.changes)}
        canHide={found.can_hide}
        onAsk={setAsk}
      />
      {ask ? (
        <PersonalDialog
          ask={ask}
          catalog={catalog}
          onClose={() => setAsk(null)}
          onDone={() => void router.invalidate()}
        />
      ) : null}
    </div>
  )
}

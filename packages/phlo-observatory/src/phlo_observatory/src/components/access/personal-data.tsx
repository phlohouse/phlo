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
  hideColumnsSql,
  maybePersonalSql,
  notPersonalSql,
  showColumnSql,
} from '@/lib/access-sql'
import { getAdminIdentity } from '@/lib/data/api/admin'
import { getPersonalDataOf } from '@/lib/data/api/personal-data'
import { useRead } from '@/lib/use-read'
import { counted, listed } from '@/lib/words'
import type { AdminAccess } from '@/lib/data/api/admin'
import type { Common } from '@/components/access/access-dialog'
import type { PersonalColumn, PersonalData } from '@/lib/data/api/personal-data'
import type { Env } from '@/lib/data/types'

type Catalog = AdminAccess['roleCatalog']

export type PersonalAsk =
  | { what: 'hide'; columns: Array<PersonalColumn> }
  | { what: 'show'; table: string; column: string }
  | { what: 'clear' | 'suggest'; table: string; columns: Array<string> }

export function PersonalDialog({
  ask,
  ...common
}: Common & { ask: PersonalAsk }) {
  if (ask.what === 'hide') return <Hide columns={ask.columns} {...common} />
  if (ask.what === 'show')
    return (
      <SqlDialog
        title={`Show ${ask.column} again`}
        action="Show it"
        doing="Showing it"
        sql={showColumnSql(ask.table, ask.column)}
        {...common}
      >
        <p className="m-0">
          Everyone who may read {ask.table} then sees {ask.column} as it is.
        </p>
      </SqlDialog>
    )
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

function Hide({
  columns,
  ...common
}: Common & { columns: Array<PersonalColumn> }) {
  const [roles, setRoles] = React.useState<Array<string>>(['admin'])
  const hidden = columns.flatMap(({ table, column, mask }) =>
    mask === null ? [] : [{ table, column, mask }],
  )
  const empty = hidden.some(({ mask }) => mask.startsWith('CAST(NULL'))
  return (
    <SqlDialog
      title={`Hide ${counted(hidden.length, 'column')} of ${hidden[0]?.table}`}
      action={hidden.length === 1 ? 'Hide it' : 'Hide them'}
      doing="Hiding"
      sql={hideColumnsSql(hidden, roles)}
      {...common}
    >
      <p className="m-0">
        Everyone else sees {empty ? '*** or nothing' : '***'} in{' '}
        {listed(hidden.map(({ column }) => column))}. The data itself stays as
        it is, and you can show {hidden.length === 1 ? 'it' : 'them'} again.
      </p>
      <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
        <legend className="p-0 pb-1.5 text-[13.5px] font-medium">
          Who still sees {hidden.length === 1 ? 'it' : 'them'}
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
                    : roles.filter((one) => one !== name),
                )
              }
            >
              {roleName(name)}
            </CheckLine>
          ))}
        </div>
        {roles.length ? null : (
          <Said tone="bad">Choose at least one role.</Said>
        )}
      </fieldset>
    </SqlDialog>
  )
}

/** The columns of one table, with what to do about those that are ticked. */
export function PersonalColumns({
  table,
  columns,
  can,
  canHide,
  frameless,
  onAsk,
}: {
  table: string
  columns: Array<PersonalColumn>
  can: boolean
  canHide: boolean
  frameless?: boolean
  onAsk: (ask: PersonalAsk) => void
}) {
  // What phlo is less sure of, or cannot hide, waits for someone to tick it.
  const [ticks, setTicks] = React.useState<Record<string, boolean>>({})
  const ticked = (one: PersonalColumn) =>
    ticks[one.column] ?? (one.confidence === 'likely' && one.mask !== null)
  const chosen = columns.filter(ticked)
  const hides = chosen.filter(({ mask }) => mask !== null)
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
          cell: ({ why, mask }) =>
            mask === null ? `${why} A rule cannot name this column.` : why,
        },
      ]}
      footer={
        <>
          <Button
            size="sm"
            disabled={!can || !canHide || !hides.length}
            onClick={() => onAsk({ what: 'hide', columns: hides })}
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

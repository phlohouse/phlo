/** Shows who sees a table's columns and rows masked, filtered or raw under access_policies. */
import { Link } from '@tanstack/react-router'
import * as React from 'react'
import {
  columnAccess,
  isRestricted,
  restrictedLabel,
  restrictedReaders,
  whom,
} from '@/lib/table-access'
import { hideSql } from '@/lib/access-sql'
import { moment, useTimeZone } from '@/lib/time'
import { CommandLine } from '@/components/activity/command-line'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { buttonVariants } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { DataTable } from '@/components/ui/table'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { Facts } from '@/components/ui/facts'
import { Labelled } from '@/components/ui/field'
import { IfPage } from '@/components/phlo/if-page'
import type { ColumnAccess, Policy } from '@/lib/table-access'
import type {
  ApiAssetDetail,
  ApiAssetQueryUsage,
  ApiAssetUsage,
  TableAccess,
} from '@/lib/data/api/assets'

const pad = 'px-3 py-3 @two/page:p-4'

const statusBadge: Record<
  TableAccess['status'],
  { label: string; variant: 'ok' | 'bad' | 'warn' | 'neutral' }
> = {
  protected: { label: 'Some of it is hidden', variant: 'ok' },
  open: { label: 'Open to everyone', variant: 'neutral' },
  not_configured: {
    label: 'Open to everyone',
    variant: 'neutral',
  },
  invalid: { label: 'The rules are wrong', variant: 'bad' },
  unenforced: { label: 'The rules aren’t applied', variant: 'bad' },
}

type Person = NonNullable<TableAccess['people']>[number]

const sees: Record<Person['sees'], string> = {
  everything: 'Everything',
  part: 'A part of it',
  nothing: 'No access',
}

const SHOWN = 20

function People({ data }: { data: TableAccess }) {
  const people = data.people ?? []
  if (!people.length) return null
  return (
    <div className="flex flex-col gap-2.5">
      <Heading level={3} size="label">
        People
      </Heading>
      <DataTable
        label="What each person sees"
        rows={people.slice(0, SHOWN)}
        rowKey={(person) => person.name}
        columns={[
          {
            key: 'name',
            head: 'Name',
            title: (person) => person.name,
            cell: (person) => person.name,
          },
          {
            key: 'roles',
            head: 'Role',
            cell: (person) => person.roles.join(', '),
          },
          {
            key: 'sees',
            head: 'Sees',
            width: '230px',
            cell: (person) => (
              <Badge variant={person.sees === 'everything' ? 'neutral' : 'ok'}>
                {sees[person.sees]}
              </Badge>
            ),
          },
        ]}
      />
      {people.length > SHOWN ? (
        <p className="text-muted-foreground m-0">
          {people.length - SHOWN} more. Type a name below to see theirs.
        </p>
      ) : null}
    </div>
  )
}

function UserCheck({ data }: { data: TableAccess }) {
  const [user, setUser] = React.useState('')
  const name = user.trim()
  const person = data.people?.find(
    (one) => one.name.toLowerCase() === name.toLowerCase(),
  )
  const surfaces = data.enforcers.flatMap((enforcer) =>
    enforcer.surfaces.map((surface) => ({ ...surface, enforcer })),
  )
  return (
    <div className="flex flex-col gap-2.5">
      <Heading level={3} size="label">
        See what one person or role gets
      </Heading>
      <Labelled label="A user name or a role">
        <Input
          value={user}
          onChange={(event) => setUser(event.target.value)}
          placeholder="analyst"
          className="max-w-[320px] font-mono"
          aria-label="A user name or a role"
        />
      </Labelled>
      {person ? (
        <p className="m-0">
          {person.name}{' '}
          {person.sees === 'nothing'
            ? 'can’t open this table.'
            : person.sees === 'part'
              ? 'sees a part of it.'
              : 'sees everything.'}
        </p>
      ) : name ? (
        <DataTable
          label={`What ${name} sees`}
          rows={surfaces}
          rowKey={(surface) => `${surface.enforcer.engine}:${surface.name}`}
          columns={[
            {
              key: 'place',
              head: 'Reading through',
              kind: 'code',
              title: (surface) => surface.name,
              cell: (surface) => surface.name,
            },
            {
              key: 'sees',
              head: 'Sees',
              width: '230px',
              cell: (surface) => {
                const hiding = data.policies.filter((policy) =>
                  isRestricted(policy, name, surface),
                )
                const denied =
                  surface.applies_to === 'listed_users' &&
                  data.allow_listed_denied.includes(name)
                return (
                  <Badge variant={hiding.length || denied ? 'ok' : 'warn'}>
                    {denied
                      ? 'No access'
                      : hiding.length
                        ? restrictedLabel(hiding)
                        : 'Everything'}
                  </Badge>
                )
              },
            },
          ]}
        />
      ) : null}
    </div>
  )
}

function summary(data: TableAccess) {
  if (data.status === 'protected') {
    const yours = data.hidden_from_you
    return `${restrictedReaders(data.policies)} ${
      yours
        ? `You are one of them: ${restrictedLabel([yours]).toLowerCase()}.`
        : 'You see all of it.'
    }`
  }
  if (data.status === 'open' && data.allow_listed_denied.length)
    return 'Whoever can read it sees every column and every row. The people listed here cannot read it at all.'
  if (data.status === 'open' || data.status === 'not_configured')
    return 'Everyone who may read it sees every column and every row.'
  return 'The rules under access_policies can’t be applied as they are written, so phlo can’t say who sees what.'
}

function AccessSummary({ data }: { data: TableAccess }) {
  const badge = statusBadge[data.status]
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Heading level={3}>Who sees what</Heading>
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </div>
      <span className="text-[13px] text-muted-foreground">{summary(data)}</span>
      {data.message ? (
        <Notice tone="bad" as="p">
          {data.message}
        </Notice>
      ) : null}
    </div>
  )
}

function ColumnTable({ rows }: { rows: Array<ColumnAccess> }) {
  return (
    <DataTable
      label="Column access"
      rows={rows}
      rowKey={(row) => row.name}
      empty="phlo hasn’t read its columns yet."
      columns={[
        {
          key: 'name',
          head: 'Column',
          kind: 'code',
          title: (row) => row.name,
          cell: (row) => (
            <>
              {row.name}
              {!row.observed ? (
                <span className="block font-sans text-xs text-warn-ink">
                  {row.labels.some(({ made_from: from }) => from)
                    ? 'Not in the table until it is built again'
                    : 'Not a column of this table'}
                </span>
              ) : null}
            </>
          ),
        },
        {
          key: 'type',
          head: 'Type',
          kind: 'code',
          className: 'text-muted-foreground',
          cell: (row) => row.type ?? 'Unknown',
        },
        ...(rows.some(({ labels }) => labels.length)
          ? [
              {
                key: 'label',
                head: 'Label',
                wrap: true,
                cell: (row: ColumnAccess) => <Labels of={row.labels} />,
              },
            ]
          : []),
        {
          key: 'hidden',
          head: 'Hidden from',
          wrap: true,
          cell: (row) =>
            row.masks.length ? (
              <span className="flex flex-col gap-1">
                {row.masks.map(({ mask, earlier, to }) => (
                  <span key={`${to}:${mask}`}>
                    {to}
                    {mask === null ? (
                      <span className="text-muted-foreground">
                        , shown as nothing
                      </span>
                    ) : (
                      <>
                        <span className="text-muted-foreground">
                          , shown as{' '}
                        </span>
                        <Mono className="text-[12.5px]">{mask}</Mono>
                      </>
                    )}
                    {earlier ? (
                      <span className="block text-muted-foreground">
                        Left from before its model changed. It goes when the
                        table is built again.
                      </span>
                    ) : null}
                  </span>
                ))}
              </span>
            ) : (
              <span className="text-muted-foreground">Nobody</span>
            ),
        },
      ]}
    />
  )
}

/** What a column is, and the column that it is made from when that says so. */
function Labels({ of }: { of: ColumnAccess['labels'] }) {
  return of.length ? (
    <span className="flex flex-col gap-1">
      {of.map(({ label, made_from: from }) => (
        <span key={label}>
          {label}
          {from ? (
            <span className="text-muted-foreground">, made from {from}</span>
          ) : null}
        </span>
      ))}
    </span>
  ) : (
    <span className="text-muted-foreground">None</span>
  )
}

function RowFilters({ policies }: { policies: Array<Policy> }) {
  const filters = policies.filter((policy) => policy.row_filter)
  return (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Rows
      </Heading>
      {filters.map((policy) => (
        <span key={whom(policy)} className="text-[13.5px]">
          Hidden from {whom(policy)}: all rows but those where{' '}
          <Mono className="rounded-[5px] bg-soft px-1.5 py-0.5 text-[12.5px]">
            {policy.row_filter}
          </Mono>
        </span>
      ))}
      {!filters.length ? (
        <span className="text-[13px] text-muted-foreground">
          Everyone sees every row.
        </span>
      ) : null}
    </div>
  )
}

/** The SQL that hides a column, to change and run on the Query page. */
function HowToHide({
  asset,
  data,
}: {
  asset: ApiAssetDetail
  data: TableAccess
}) {
  const column = asset.columns.at(0)?.name ?? 'email'
  const sql = hideSql(data.table_name, column)
  return (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Hide something
      </Heading>
      <span className="text-[13px] text-muted-foreground">
        An administrator can hide a column or some rows from a role, or from
        everyone except a role, with SQL. DROP MASK shows it again.
      </span>
      <CommandLine prompt="" what="the SQL" command={sql} />
      <IfPage name="query">
        <Link
          to="/query"
          search={{ env: data.env, sql }}
          className={cn(buttonVariants({ variant: 'outline' }), 'self-start')}
        >
          Open it on the Query page
        </Link>
      </IfPage>
    </div>
  )
}

function AllowLists({ data }: { data: TableAccess }) {
  if (!data.allow_listed_readers.length && !data.allow_listed_denied.length)
    return null
  const group = (label: string, users: Array<string>) =>
    users.length ? (
      <div className="flex flex-col gap-1.5">
        <span className="text-[12.5px] text-muted-foreground">{label}</span>
        <div className="flex flex-wrap gap-1.5">
          {users.map((user) => (
            <Badge key={user} variant="outline">
              <Mono>{user}</Mono>
            </Badge>
          ))}
        </div>
      </div>
    ) : null
  return (
    <div className="flex flex-col gap-2">
      <Heading level={3} size="label">
        Who can read it at all
      </Heading>
      {group('Can read this table', data.allow_listed_readers)}
      {group('Cannot read this table', data.allow_listed_denied)}
      <span className="text-[12.5px] text-muted-foreground">
        These people can only read the tables that are named for them.
      </span>
    </div>
  )
}

/** How often people looked at the table lately. Only what phlo saw itself is counted. */
function Use({
  opened,
  queries,
}: {
  opened: ApiAssetUsage | null
  queries: ApiAssetQueryUsage | null
}) {
  const zone = useTimeZone()
  const latest = [
    ...(opened?.items ?? []).map((item) => item.observed_at),
    ...(queries?.items ?? []).map((item) => item.occurred_at),
  ]
    .sort()
    .at(-1)
  const times = (
    page: { items: Array<unknown>; next_cursor: string | null } | null,
  ) =>
    page
      ? `${page.items.length}${page.next_cursor ? ' or more' : ''}`
      : 'Not known'
  return (
    <div className="flex flex-col gap-2">
      <Heading level={3} size="label">
        How much it’s used
      </Heading>
      <Facts
        keyWidth={150}
        className="text-[13px]"
        items={[
          ['Opened here', times(opened)],
          ['Read by queries', times(queries)],
          [
            'Last used',
            latest
              ? moment(latest, zone, new Date().toISOString())
              : 'Not seen yet',
          ],
        ]}
      />
      <span className="text-[12.5px] text-muted-foreground">
        phlo counts what it sees. Tools that read the files themselves aren’t in
        it.
      </span>
    </div>
  )
}

export function AccessTab({
  asset,
  data,
  opened,
  queries,
  children,
}: {
  asset: ApiAssetDetail
  data: TableAccess | null
  opened: ApiAssetUsage | null
  queries: ApiAssetQueryUsage | null
  /** What else there is to decide about who sees it. */
  children?: React.ReactNode
}) {
  const hides = data?.status === 'protected'
  const tells = hides || Boolean(data?.labels.length)
  return (
    <section className={cn(pad, 'flex min-w-0 flex-col gap-[22px]')}>
      {data ? (
        <>
          <AccessSummary data={data} />
          {children}
          {data.not_followed ? (
            <Notice tone="warn">{data.not_followed}</Notice>
          ) : null}
          {tells ? (
            <ColumnTable
              rows={columnAccess(asset.columns, data.policies, data.labels)}
            />
          ) : null}
          {hides ? (
            <>
              {data.still_open.map((open) => (
                <Notice key={open} tone="warn">
                  {open}
                </Notice>
              ))}
              <RowFilters policies={data.policies} />
              <People data={data} />
              {data.enforcers.length ? <UserCheck data={data} /> : null}
            </>
          ) : null}
          <AllowLists data={data} />
          {data.enforcers.length && data.status !== 'invalid' ? (
            <HowToHide asset={asset} data={data} />
          ) : null}
        </>
      ) : (
        <p className="m-0 text-[13px] text-text-3">
          phlo doesn’t know which table in the lakehouse this is, so it can’t
          say who sees it.
        </p>
      )}
      <Use opened={opened} queries={queries} />
    </section>
  )
}

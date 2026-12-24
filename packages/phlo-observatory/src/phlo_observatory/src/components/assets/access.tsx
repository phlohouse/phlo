/** Shows who sees a table's columns and rows masked, filtered or raw under access_policies. */
import * as React from 'react'
import {
  appliesToLabel,
  columnAccess,
  isRestricted,
  restrictedLabel,
  restrictedReaders,
} from '@/lib/table-access'
import { moment, useTimeZone } from '@/lib/time'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { DataTable } from '@/components/ui/table'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { SidePanel } from '@/components/ui/side'
import { Facts } from '@/components/ui/facts'
import { Labelled } from '@/components/ui/field'
import type { ColumnAccess } from '@/lib/table-access'
import type {
  ApiAssetDetail,
  ApiAssetQueryUsage,
  ApiAssetUsage,
  TableAccess,
} from '@/lib/data/api/assets'

const pad = 'px-3 py-3 lg:p-4'

type Policy = NonNullable<TableAccess['policy']>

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

const surfaceVariant = {
  listed_users: 'info',
  everyone: 'ok',
  nobody: 'warn',
} as const

function Surfaces({ data }: { data: TableAccess }) {
  const enforcers = [...data.enforcers].sort(
    (a, b) => Number(b.selected) - Number(a.selected),
  )
  return (
    <div className="flex flex-col gap-3">
      <Heading level={3} size="label">
        Where this holds
      </Heading>
      {enforcers.map((enforcer) => (
        <div
          key={enforcer.engine}
          className="flex flex-col gap-2 rounded-[10px] border border-border-card p-3"
        >
          <div className="flex items-center gap-2">
            <Mono className="text-[13px] font-medium">{enforcer.engine}</Mono>
            {enforcer.selected ? (
              <Badge variant="branch" size="sm">
                Used here
              </Badge>
            ) : null}
          </div>
          {enforcer.surfaces.map((surface) => (
            <div key={surface.name} className="flex flex-col gap-1">
              <div className="flex items-center gap-2">
                <Mono className="text-[12.5px] text-text-2">
                  {surface.name}
                </Mono>
                <Badge
                  variant={surfaceVariant[surface.applies_to]}
                  size="sm"
                  className="ml-auto"
                >
                  {appliesToLabel[surface.applies_to]}
                </Badge>
              </div>
              <span className="text-[12.5px] leading-snug text-muted-foreground">
                {surface.description}
              </span>
            </div>
          ))}
        </div>
      ))}
      {!enforcers.length ? (
        <span className="text-[13px] text-muted-foreground">
          No installed engine can hide columns or rows.
        </span>
      ) : null}
      {data.unenforced_engines.length ? (
        <Notice tone="warn" className="flex flex-col gap-1.5">
          <span className="font-medium">Not hidden everywhere</span>
          <span>
            {data.unenforced_engines.join(', ')}{' '}
            {data.unenforced_engines.length === 1 ? 'does' : 'do'} not hide
            anything. Whoever reads this data there, such as from a published
            copy, sees all of it.
          </span>
        </Notice>
      ) : null}
    </div>
  )
}

function UserCheck({ policy, data }: { policy: Policy; data: TableAccess }) {
  const [user, setUser] = React.useState('')
  const name = user.trim()
  const surfaces = data.enforcers.flatMap((enforcer) =>
    enforcer.surfaces.map((surface) => ({ ...surface, enforcer })),
  )
  return (
    <div className="flex flex-col gap-2.5">
      <Heading level={3} size="label">
        See what one person gets
      </Heading>
      <Labelled label="Their user name">
        <Input
          value={user}
          onChange={(event) => setUser(event.target.value)}
          placeholder="analyst"
          className="max-w-[320px] font-mono"
          aria-label="Their user name"
        />
      </Labelled>
      {name ? (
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
              width: '190px',
              cell: (surface) => {
                const restricted = isRestricted(
                  policy,
                  name,
                  surface.applies_to,
                )
                const denied =
                  surface.applies_to === 'listed_users' &&
                  data.allow_listed_denied.includes(name)
                return (
                  <Badge variant={restricted || denied ? 'ok' : 'warn'}>
                    {denied
                      ? 'No access'
                      : restricted
                        ? restrictedLabel(policy)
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

function summary(data: TableAccess, policy: Policy | null) {
  if (policy)
    return `${restrictedReaders(policy)} Some places, such as Observatory itself, read for everyone at once, so there nobody sees more.`
  if (data.status === 'open' && data.allow_listed_denied.length)
    return 'Whoever can read it sees every column and every row. The people listed here cannot read it at all.'
  if (data.status === 'open')
    return `Everyone sees every column and every row. To hide some of it, add an entry for ${data.table_name} under access_policies, in a file in access/tables or in phlo.yaml.`
  if (data.status === 'not_configured')
    return `Everyone sees every column and every row. To hide some of it, add an entry for ${data.table_name} under access_policies, in a file in access/tables or in phlo.yaml.`
  return 'The rules under access_policies can’t be applied as they are written, so phlo can’t say who sees what.'
}

function AccessSummary({
  data,
  policy,
}: {
  data: TableAccess
  policy: Policy | null
}) {
  const badge = statusBadge[data.status]
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Heading level={3}>Who sees what</Heading>
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </div>
      <span className="text-[13px] text-muted-foreground">
        {summary(data, policy)}
      </span>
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
                  Not a column of this table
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
        {
          key: 'hidden',
          head: 'Hidden from some',
          wrap: true,
          cell: (row) =>
            row.mask ? (
              <span className="flex items-center gap-2">
                <Badge variant="info" size="sm">
                  Hidden
                </Badge>
                <Mono className="text-[12.5px]">{row.mask}</Mono>
              </span>
            ) : (
              <span className="text-muted-foreground">The value</span>
            ),
        },
        {
          key: 'others',
          head: 'Everyone else',
          className: 'text-muted-foreground',
          cell: () => 'The value',
        },
      ]}
    />
  )
}

function RowFilter({ policy }: { policy: Policy }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Rows
      </Heading>
      {policy.row_filter ? (
        <span className="text-[13.5px]">
          Those people only see rows where{' '}
          <Mono className="rounded-[5px] bg-soft px-1.5 py-0.5 text-[12.5px]">
            {policy.row_filter}
          </Mono>
          . Everyone else sees every row.
        </span>
      ) : (
        <span className="text-[13px] text-muted-foreground">
          Everyone sees every row.
        </span>
      )}
    </div>
  )
}

function PolicyUsers({ policy }: { policy: Policy }) {
  return (
    <div className="flex flex-col gap-2">
      <Heading level={3} size="label">
        {policy.users ? 'Hidden from' : 'Who sees everything'}
      </Heading>
      <div className="flex flex-wrap gap-1.5">
        {(policy.users ?? policy.except_users ?? []).map((user) => (
          <Badge key={user} variant="outline">
            <Mono>{user}</Mono>
          </Badge>
        ))}
      </div>
      <span className="text-[12.5px] text-muted-foreground">
        {policy.users
          ? 'Everyone else sees everything.'
          : 'It is hidden from everyone else.'}{' '}
        The rule is <Mono>{policy.table}</Mono>
        {policy.catalog ? (
          <>
            {' '}
            in the catalogue <Mono>{policy.catalog}</Mono>
          </>
        ) : (
          ''
        )}
        .
      </span>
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
}: {
  asset: ApiAssetDetail
  data: TableAccess | null
  opened: ApiAssetUsage | null
  queries: ApiAssetQueryUsage | null
}) {
  const policy = data?.status === 'protected' ? data.policy : null
  return (
    <div className="grid min-h-0 grid-cols-1 @4xl:grid-cols-[minmax(0,1fr)_300px]">
      <section className={cn(pad, 'flex min-w-0 flex-col gap-[22px]')}>
        {data ? (
          <>
            <AccessSummary data={data} policy={policy} />
            {policy ? (
              <ColumnTable rows={columnAccess(asset.columns, policy)} />
            ) : null}
            {policy ? <RowFilter policy={policy} /> : null}
            {policy && data.enforcers.length ? (
              <UserCheck policy={policy} data={data} />
            ) : null}
          </>
        ) : (
          <p className="m-0 text-[13px] text-text-3">
            phlo doesn’t know which table in the lakehouse this is, so it can’t
            say who sees it.
          </p>
        )}
      </section>
      <SidePanel from="pane">
        {policy ? <PolicyUsers policy={policy} /> : null}
        {data ? (
          <>
            <AllowLists data={data} />
            {policy ? <Surfaces data={data} /> : null}
          </>
        ) : null}
        <Use opened={opened} queries={queries} />
      </SidePanel>
    </div>
  )
}

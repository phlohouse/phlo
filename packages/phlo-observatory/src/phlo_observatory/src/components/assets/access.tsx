/** Shows who sees a table's columns and rows masked, filtered or raw under access_policies. */
import * as React from 'react'
import {
  appliesToLabel,
  columnAccess,
  isRestricted,
  restrictedLabel,
  restrictedReaders,
} from '@/lib/table-access'
import { Eyebrow } from '@/components/phlo/page'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import type { ColumnAccess } from '@/lib/table-access'
import type { ApiAssetDetail, TableAccess } from '@/lib/data/api/assets'

const pad = 'px-4 py-5 lg:px-7'

type Policy = NonNullable<TableAccess['policy']>

const statusBadge: Record<
  TableAccess['status'],
  { label: string; variant: 'ok' | 'bad' | 'warn' | 'neutral' }
> = {
  protected: { label: 'Protected by access_policies', variant: 'ok' },
  open: { label: 'No access policy', variant: 'neutral' },
  not_configured: {
    label: 'access_policies not configured',
    variant: 'neutral',
  },
  invalid: { label: 'access_policies invalid', variant: 'bad' },
  unenforced: { label: 'access_policies not enforced', variant: 'bad' },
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
      <Eyebrow>Where masks apply</Eyebrow>
      {enforcers.map((enforcer) => (
        <div
          key={enforcer.engine}
          className="flex flex-col gap-2 rounded-[10px] border border-border-card p-3"
        >
          <div className="flex items-center gap-2">
            <Mono className="text-[13px] font-medium">{enforcer.engine}</Mono>
            {enforcer.selected ? (
              <Badge variant="branch" size="sm">
                Selected engine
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
          No installed engine declares the access_policy_enforcer capability.
        </span>
      ) : null}
      {data.unenforced_engines.length ? (
        <div className="flex flex-col gap-1.5 rounded-[10px] bg-warn-soft p-3 text-[12.5px] text-warn-ink">
          <span className="font-medium">Not covered</span>
          <span>
            {data.unenforced_engines.join(', ')}{' '}
            {data.unenforced_engines.length === 1 ? 'does' : 'do'} not apply
            access_policies. Anyone reading this data there, such as a published
            copy, sees raw values.
          </span>
        </div>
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
      <Eyebrow>Check a user</Eyebrow>
      <label className="flex flex-col gap-1.5 text-[13px] text-muted-foreground">
        <span>User name, as the engine sees it</span>
        <Input
          value={user}
          onChange={(event) => setUser(event.target.value)}
          placeholder="analyst"
          className="max-w-[320px] font-mono"
          aria-label="User name to check"
        />
      </label>
      {name ? (
        <div role="table" aria-label={`What ${name} sees`}>
          {surfaces.map((surface) => {
            const restricted = isRestricted(policy, name, surface.applies_to)
            const denied =
              surface.applies_to === 'listed_users' &&
              data.allow_listed_denied.includes(name)
            return (
              <div
                role="row"
                key={`${surface.enforcer.engine}:${surface.name}`}
                className="grid h-10 grid-cols-[minmax(0,1fr)_190px] items-center gap-x-3.5 border-b border-line-soft text-[13.5px] last:border-0"
              >
                <Mono role="cell" className="truncate">
                  {surface.name}
                </Mono>
                <span role="cell">
                  <Badge variant={restricted || denied ? 'ok' : 'warn'}>
                    {denied
                      ? 'No access'
                      : restricted
                        ? restrictedLabel(policy)
                        : 'Raw data'}
                  </Badge>
                </span>
              </div>
            )
          })}
        </div>
      ) : null}
    </div>
  )
}

function summary(data: TableAccess, policy: Policy | null) {
  if (policy)
    return `${restrictedReaders(policy)} Where an engine runs as a service identity, every reader is restricted.`
  if (data.status === 'open' && data.allow_listed_denied.length)
    return `No access_policies entry masks ${data.table_name}. Every reader sees every column and row, except users an allow-list limits to other tables, who cannot read it.`
  if (data.status === 'open')
    return `No access_policies entry covers ${data.table_name}, so every reader sees every column and row.`
  if (data.status === 'not_configured')
    return 'phlo.yaml has no access_policies, so every reader sees every column and row. Add an entry for this table to mask columns or filter rows.'
  return 'The policies cannot be applied as configured, so this view cannot say who sees what.'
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
        <h3 className="m-0 text-[15px] font-medium">Column access</h3>
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </div>
      <span className="text-[13px] text-muted-foreground">
        {summary(data, policy)}
      </span>
      {data.message ? (
        <p
          role="alert"
          className="m-0 rounded-[10px] bg-bad-soft px-3 py-2 font-mono text-[12.5px] text-bad-ink"
        >
          {data.message}
        </p>
      ) : null}
    </div>
  )
}

const columnGrid =
  'grid grid-cols-[170px_110px_minmax(0,1fr)_130px] items-center gap-x-3.5 border-b border-line-soft'

function ColumnRow({ row }: { row: ColumnAccess }) {
  return (
    <div
      role="row"
      className={cn(columnGrid, 'min-h-10 py-1.5 text-[13.5px] last:border-0')}
    >
      <span role="cell" className="flex min-w-0 flex-col">
        <Mono className="truncate">{row.name}</Mono>
        {!row.observed ? (
          <span className="text-[11.5px] text-warn-ink">
            Not in the observed schema
          </span>
        ) : null}
      </span>
      <Mono role="cell" className="truncate text-muted-foreground">
        {row.type ?? 'Unknown'}
      </Mono>
      <span role="cell" className="flex min-w-0 items-center gap-2">
        {row.mask ? (
          <>
            <Badge variant="info" size="sm">
              Masked
            </Badge>
            <Mono className="text-[12.5px] [overflow-wrap:anywhere]">
              {row.mask}
            </Mono>
          </>
        ) : (
          <span className="text-muted-foreground">Raw value</span>
        )}
      </span>
      <span role="cell" className="text-muted-foreground">
        Raw value
      </span>
    </div>
  )
}

function ColumnTable({ rows }: { rows: Array<ColumnAccess> }) {
  return (
    <div
      role="table"
      aria-label="Column access"
      tabIndex={0}
      className="overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <div className="min-w-[620px]">
        <div
          role="row"
          className={cn(columnGrid, 'h-8 text-xs text-muted-foreground')}
        >
          <span role="columnheader">Column</span>
          <span role="columnheader">Type</span>
          <span role="columnheader">Restricted readers see</span>
          <span role="columnheader">Everyone else sees</span>
        </div>
        {rows.map((row) => (
          <ColumnRow key={row.name} row={row} />
        ))}
        {!rows.length ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">
            No column schema has been observed.
          </p>
        ) : null}
      </div>
    </div>
  )
}

function RowFilter({ policy }: { policy: Policy }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Eyebrow>Rows</Eyebrow>
      {policy.row_filter ? (
        <span className="text-[13.5px]">
          Restricted readers only see rows where{' '}
          <Mono className="rounded-[5px] bg-soft px-1.5 py-0.5 text-[12.5px]">
            {policy.row_filter}
          </Mono>
          . Everyone else sees every row.
        </span>
      ) : (
        <span className="text-[13px] text-muted-foreground">
          No row filter: every reader sees every row.
        </span>
      )}
    </div>
  )
}

function PolicyUsers({ policy }: { policy: Policy }) {
  return (
    <div className="flex flex-col gap-2">
      <Eyebrow>
        {policy.users ? 'Restricted users' : 'Unrestricted users'}
      </Eyebrow>
      <div className="flex flex-wrap gap-1.5">
        {(policy.users ?? policy.except_users ?? []).map((user) => (
          <Badge key={user} variant="outline">
            <Mono>{user}</Mono>
          </Badge>
        ))}
      </div>
      <span className="text-[12.5px] text-muted-foreground">
        {policy.users
          ? 'Engines that know the user restrict only these users.'
          : 'Engines that know the user restrict everyone but these users.'}{' '}
        Policy entry <Mono>{policy.table}</Mono>
        {policy.catalog ? (
          <>
            {' '}
            in catalog <Mono>{policy.catalog}</Mono>
          </>
        ) : (
          ' in every catalog'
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
      <Eyebrow>Table allow-lists</Eyebrow>
      {group('Allowed to read this table', data.allow_listed_readers)}
      {group('Cannot read this table', data.allow_listed_denied)}
      <span className="text-[12.5px] text-muted-foreground">
        These users read only the tables their allow-lists name, on engines that
        know the user.
      </span>
    </div>
  )
}

const applicable = new Set<TableAccess['status']>([
  'protected',
  'open',
  'not_configured',
])

export function AccessTab({
  asset,
  data,
}: {
  asset: ApiAssetDetail
  data: TableAccess
}) {
  const policy = data.status === 'protected' ? data.policy : null
  return (
    <div className="grid min-h-0 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_360px]">
      <section className={cn(pad, 'flex min-w-0 flex-col gap-[22px]')}>
        <AccessSummary data={data} policy={policy} />
        {applicable.has(data.status) ? (
          <ColumnTable rows={columnAccess(asset.columns, policy)} />
        ) : null}
        {policy ? <RowFilter policy={policy} /> : null}
        {policy && data.enforcers.length ? (
          <UserCheck policy={policy} data={data} />
        ) : null}
      </section>
      <aside className="flex flex-col gap-[22px] border-t border-line px-4 py-5 lg:border-t-0 lg:border-l lg:px-6">
        {policy ? <PolicyUsers policy={policy} /> : null}
        <AllowLists data={data} />
        <Surfaces data={data} />
      </aside>
    </div>
  )
}

/** Lists what went wrong, and shows one of them beside the list. */
import { Link } from '@tanstack/react-router'
import {
  IncidentOwner,
  WhatHappened,
} from '@/components/incidents/what-happened'
import { shortIncidentId } from '@/lib/incident-id'
import { ago, dayAndClock } from '@/lib/time'
import { sentence, tableName } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { IncidentActions } from '@/components/incidents/header-actions'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { Block, PickHeader } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { MarkTone } from '@/components/ui/marks'
import type { Column } from '@/components/ui/table'
import type { IncidentRecord } from '@/lib/data/api/incidents'

export const NOBODY = 'Nobody yet'

/** What the list can be narrowed by, and what each incident says for it. */
const parts = {
  severity: { every: 'Any severity', of: (item) => [item.severity] },
  layer: { every: 'Every layer', of: (item) => item.layers },
  kind: { every: 'Every kind', of: (item) => [item.kind] },
  owner: { every: 'Every owner', of: (item) => [item.owner ?? NOBODY] },
} satisfies Record<
  string,
  { every: string; of: (item: IncidentRecord) => Array<string> }
>
type Part = keyof typeof parts
const partNames: Array<Part> = ['severity', 'layer', 'kind', 'owner']
export type Filters = { q?: string } & Partial<Record<Part, string>>

export const incidentKinds: Record<string, string> = {
  freshness: 'Old data',
  schema: 'Changed columns',
  data_quality: 'Wrong data',
  performance: 'Slow',
  catalog: 'Tables cannot be opened',
  audit: 'Something for the record',
}

export const incidentWords = (value: string) =>
  sentence(value.replaceAll('_', ' '))

export const applyFilters = (items: Array<IncidentRecord>, filters: Filters) =>
  items.filter(
    (item) =>
      [item.title, item.id, item.asset_id, ...item.asset_ids]
        .join(' ')
        .toLowerCase()
        .includes((filters.q ?? '').toLowerCase()) &&
      partNames.every((part) => {
        const chosen = filters[part]
        return !chosen || parts[part].of(item).includes(chosen)
      }),
  )

export function IncidentFilters({
  incidents,
  filters,
  onPick,
}: {
  incidents: Array<IncidentRecord>
  filters: Filters
  onPick: (next: Filters) => void
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
      <SearchBox
        value={filters.q ?? ''}
        placeholder="Find an incident or table"
        onChange={(q) => onPick({ ...filters, q: q || undefined })}
        className="w-full min-w-40 @min-[40rem]/page:flex-1"
      />
      {partNames.map((part) => {
        const { every, of } = parts[part]
        const values = [...new Set(incidents.flatMap(of))].sort()
        return values.length > 1 || filters[part] ? (
          <Select
            key={part}
            aria-label={incidentWords(part)}
            className="w-[124px]"
            value={filters[part] ?? ''}
            onValueChange={(value) =>
              onPick({ ...filters, [part]: value || undefined })
            }
            options={[
              { value: '', label: every },
              ...values.map((value) => ({
                value,
                label:
                  part === 'owner'
                    ? value
                    : (incidentKinds[value] ?? incidentWords(value)),
              })),
            ]}
          />
        ) : null
      })}
    </div>
  )
}

export const incidentStates: Record<
  IncidentRecord['status'],
  { says: string; tone: MarkTone }
> = {
  open: { says: 'Open', tone: 'bad' },
  acknowledged: { says: 'Being looked at', tone: 'warn' },
  resolved: { says: 'Resolved', tone: 'ok' },
}

const columns = (
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<IncidentRecord>> => [
  {
    key: 'incident',
    head: 'Incident',
    title: ({ title }) => title,
    className: '@max-two/page:w-full',
    cell: (incident) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={incidentStates[incident.status].tone} />
        <RowButton
          onClick={() => onPick(incident.id)}
          aria-current={incident.id === picked ? 'true' : undefined}
          className="font-medium"
        >
          {incident.title}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'state',
    head: 'State',
    width: '116px',
    className: 'text-muted-foreground',
    cell: ({ status }) => incidentStates[status].says,
  },
  {
    key: 'severity',
    head: 'Severity',
    width: '80px',
    className: 'text-muted-foreground',
    cell: ({ severity }) => incidentWords(severity),
  },
  {
    key: 'owner',
    head: 'Owner',
    width: '18%',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: ({ owner }) => owner ?? undefined,
    cell: ({ owner }) => owner ?? NOBODY,
  },
  {
    key: 'opened',
    head: 'Opened',
    width: '92px',
    className: 'text-muted-foreground',
    cell: ({ created_at }) => ago(created_at, now),
  },
]

export function IncidentRows({
  rows,
  now,
  picked,
  onPick,
  empty,
}: {
  rows: Array<IncidentRecord>
  now: string
  picked: string | undefined
  onPick: (id: string) => void
  empty: string
}) {
  return (
    <DataTable
      label="Incidents"
      frameless
      stacks
      rows={rows}
      rowKey={({ id }) => id}
      isSelected={({ id }) => id === picked}
      columns={columns(now, picked, onPick)}
      empty={empty}
    />
  )
}

export function IncidentPane({
  env,
  incident,
  zone,
  ...steps
}: Steps & { env: string; incident: IncidentRecord; zone: string }) {
  const tables = incident.asset_ids.length
    ? incident.asset_ids
    : [incident.asset_id]
  const undelivered = incident.effects.filter(
    ({ status }) => status === 'failed',
  )
  return (
    <>
      <PickHeader
        mark={<StateMark tone={incidentStates[incident.status].tone} />}
        title={incident.title}
        {...steps}
        actions={
          <>
            <Link
              to="/incidents/$incidentId"
              params={{ incidentId: incident.id }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Open
            </Link>
            <IncidentActions env={env} incident={incident} />
          </>
        }
      >
        <WhatHappened env={env} incident={incident} />
      </PickHeader>
      <FactStrip
        items={[
          ['State', incidentStates[incident.status].says],
          ['Severity', incidentWords(incident.severity)],
          [
            'Owner',
            <IncidentOwner key="owner" env={env} incident={incident} />,
          ],
          ['Opened', dayAndClock(incident.created_at, zone)],
        ]}
      />
      {undelivered.map((effect) => (
        <Said
          key={effect.id}
          tone="bad"
          className="border-b border-line px-3 py-1.5"
        >
          {effect.kind === 'pause'
            ? 'phlo could not pause the tables that use it.'
            : effect.kind === 'resume'
              ? 'phlo could not start every schedule that it paused.'
              : 'phlo could not tell anyone about it.'}{' '}
          {effect.error}
        </Said>
      ))}
      <Block title={tables.length === 1 ? 'Its table' : 'Its tables'}>
        <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0">
          {tables.map((asset) => (
            <li key={asset} className="min-w-0">
              <Link
                to="/assets/$assetId"
                params={{ assetId: asset }}
                search={{ env }}
                title={asset}
                className="block truncate font-mono text-[12.5px]"
              >
                {tableName(asset)}
              </Link>
            </li>
          ))}
        </ul>
      </Block>
      <Block title="About it">
        <Said>
          {incidentKinds[incident.kind] ?? incidentWords(incident.kind)}.
          Changed last {dayAndClock(incident.updated_at, zone)}. Its number is{' '}
          <span className="font-mono text-[12px]">
            #{shortIncidentId(incident.id)}
          </span>
          .
        </Said>
      </Block>
    </>
  )
}

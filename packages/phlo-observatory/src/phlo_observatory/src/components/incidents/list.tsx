/** Filters and renders grouped incident records. */
import { Link } from '@tanstack/react-router'
import { CheckIcon, PlusIcon, XIcon } from 'lucide-react'
import { shortIncidentId } from '@/lib/incident-id'
import { cn } from '@/lib/utils'
import { Badge } from '@/components/ui/badge'
import { Eyebrow } from '@/components/phlo/page'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { IncidentRecord } from '@/lib/data/api/incidents'

export type FilterKey = 'kind' | 'owner' | 'status' | 'severity' | 'layer'
export type Filters = Partial<Record<FilterKey, string>>
export const applyFilters = (items: Array<IncidentRecord>, filters: Filters) =>
  items.filter((item) =>
    (Object.keys(filters) as Array<FilterKey>).every(
      (key) =>
        !filters[key] ||
        (key === 'layer'
          ? item.layers.includes(filters[key])
          : (item[key] ?? 'Unassigned') === filters[key]),
    ),
  )

export function FilterChip({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value?: string
  options: Array<string>
  onChange: (value?: string) => void
}) {
  const active = value !== undefined
  return (
    <span
      className={cn(
        'inline-flex h-10 items-center rounded-full border text-[13px] sm:h-[30px]',
        active
          ? 'border-foreground bg-foreground text-background'
          : 'border-dashed border-skip-line bg-card text-text-2',
      )}
    >
      <DropdownMenu>
        <DropdownMenuTrigger
          className={cn(
            'inline-flex h-full cursor-pointer items-center gap-1.5 rounded-full px-3 outline-none',
            active && 'pr-1.5',
          )}
        >
          {active ? (
            <>
              {label} <span className="opacity-75">·</span> {cap(value)}
            </>
          ) : (
            <>
              <PlusIcon className="size-3" /> {label}
            </>
          )}
        </DropdownMenuTrigger>
        <DropdownMenuContent>
          {options.map((option) => (
            <DropdownMenuItem
              key={option}
              onClick={() => onChange(option === value ? undefined : option)}
            >
              <CheckIcon
                className={cn(
                  'size-3.5',
                  option === value ? 'text-primary' : 'invisible',
                )}
              />{' '}
              {cap(option)}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      {active ? (
        <button
          type="button"
          aria-label={`Clear ${label.toLowerCase()} filter`}
          onClick={() => onChange()}
          className="mr-1 inline-flex size-7 items-center justify-center rounded-full sm:size-5"
        >
          <XIcon className="size-3" />
        </button>
      ) : null}
    </span>
  )
}

const age = (date: string) => {
  const minutes = Math.max(
    0,
    Math.floor((Date.now() - new Date(date).getTime()) / 60_000),
  )
  if (minutes < 60) return `${minutes} min`
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h`
  return `${Math.floor(minutes / 1440)} d`
}
const cap = (value: string) =>
  value.replaceAll('_', ' ').replace(/^./, (letter) => letter.toUpperCase())

const incidentColumns: Array<Column<IncidentRecord>> = [
  {
    key: 'incident',
    head: 'Incident',
    title: (incident) => incident.title,
    className: 'max-lg:w-full',
    cell: (incident) => (
      <Link
        to="/incidents/$incidentId"
        params={{ incidentId: incident.id }}
        search={(current) => ({ env: current.env })}
        className={cn(rowLinkClass, 'font-medium')}
      >
        {incident.title}
      </Link>
    ),
  },
  {
    key: 'id',
    head: 'ID',
    kind: 'code',
    width: '84px',
    className: 'text-muted-foreground',
    title: (incident) => incident.id,
    cell: (incident) => `#${shortIncidentId(incident.id)}`,
  },
  {
    key: 'kind',
    head: 'Kind',
    width: '150px',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: (incident) => cap(incident.kind),
  },
  {
    key: 'layer',
    head: 'Layer',
    width: '92px',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: (incident) => incident.layers.join(', ') || 'Unknown',
  },
  {
    key: 'severity',
    head: 'Severity',
    width: '92px',
    className: 'text-muted-foreground',
    cell: (incident) => cap(incident.severity),
  },
  {
    key: 'status',
    head: 'Status',
    width: '140px',
    cell: (incident) => (
      <Badge
        variant={
          incident.status === 'resolved'
            ? 'ok'
            : incident.status === 'acknowledged'
              ? 'warn'
              : 'bad'
        }
      >
        {cap(incident.status)}
      </Badge>
    ),
  },
  {
    key: 'owner',
    head: 'Owner',
    width: '130px',
    title: (incident) => incident.owner ?? undefined,
    cell: (incident) => incident.owner ?? 'Unassigned',
  },
  {
    key: 'opened',
    head: 'Opened',
    kind: 'number',
    width: '84px',
    className: 'text-muted-foreground max-lg:ml-auto',
    cell: (incident) => age(incident.created_at),
  },
]

export function IncidentGroup({
  title,
  note,
  incidents,
}: {
  title: string
  note?: string
  incidents: Array<IncidentRecord>
  headed?: boolean
}) {
  return (
    <section className="flex flex-col gap-2.5 px-4 pt-4 lg:px-5">
      <div className="flex items-baseline gap-2">
        <Eyebrow>{title}</Eyebrow>
        {note ? (
          <span className="ml-auto text-[12.5px] text-muted-foreground">
            {note}
          </span>
        ) : null}
      </div>
      <DataTable
        label={title}
        stacks
        rows={incidents}
        rowKey={(incident) => incident.id}
        columns={incidentColumns}
      />
    </section>
  )
}

export function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value?: string
  options: Array<string>
  onChange: (value?: string) => void
}) {
  return (
    <label className="flex items-center gap-2 text-[13px] text-muted-foreground">
      <span>{label}</span>
      <select
        value={value ?? ''}
        onChange={(event) => onChange(event.target.value || undefined)}
        className={cn(
          'h-9 rounded-lg border border-input bg-card px-2 text-foreground',
        )}
      >
        <option value="">All</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {cap(option)}
          </option>
        ))}
      </select>
    </label>
  )
}

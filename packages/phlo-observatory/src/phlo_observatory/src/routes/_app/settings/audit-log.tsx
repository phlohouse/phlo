/** Defines the searchable audit-log route with verification and export controls. */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import {
  ChevronDownIcon,
  DownloadIcon,
  PlusIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
  XIcon,
} from 'lucide-react'
import { z } from 'zod'
import { getAuditLog } from '@/lib/data/api/admin'
import { auditLogCsv, signatureEvidence } from '@/lib/audit-log'
import { PageHeader } from '@/components/phlo/page'
import { AuditDetail } from '@/components/settings/audit-detail'
import { SettingsFrame } from '@/components/settings/frame'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { cn } from '@/lib/utils'
import { DataTable, RowButton } from '@/components/ui/table'
import type { AuditRecord } from '@/lib/data/api/admin'

export const Route = createFileRoute('/_app/settings/audit-log')({
  validateSearch: z.object({
    range: z.enum(['week', 'all', 'custom']).default('week'),
    from: z.iso.date().optional(),
    to: z.iso.date().optional(),
    actor: z.string().optional(),
    action: z.string().optional(),
    signed: z.boolean().default(false),
    after: z.number().int().nonnegative().optional(),
  }),
  loaderDeps: ({ search }) => ({
    range: search.range,
    from: search.from,
    to: search.to,
    actor: search.actor,
    action: search.action,
    signed: search.signed,
    after: search.after,
  }),
  loader: ({ deps }) => {
    const today = new Date()
    today.setUTCHours(0, 0, 0, 0)
    const since =
      deps.range === 'week'
        ? new Date(today.valueOf() - 6 * 86400000).toISOString()
        : deps.range === 'custom' && deps.from
          ? `${deps.from}T00:00:00Z`
          : undefined
    const until =
      deps.range === 'custom' && deps.to
        ? new Date(
            new Date(`${deps.to}T00:00:00Z`).valueOf() + 86400000,
          ).toISOString()
        : undefined
    return getAuditLog({
      data: {
        since,
        until,
        actor_subject: deps.actor,
        action: deps.action,
        signed_only: deps.signed,
        after: deps.after,
      },
    })
  },
  head: () => ({ meta: [{ title: 'Audit log · phlo' }] }),
  component: AuditLogPage,
})

const chip =
  'flex h-10 shrink-0 cursor-pointer items-center gap-1.5 rounded-full border px-3 text-[13px] whitespace-nowrap lg:h-[30px]'
const chipOff =
  'border-dashed border-skip-line bg-card text-text-2 hover:bg-soft'
const chipOn = 'border-foreground bg-foreground text-background'

function AuditLogPage() {
  const data = Route.useLoaderData()
  const [selectedSequence, setSelectedSequence] = React.useState<number | null>(
    data.items[0]?.sequence_number ?? null,
  )
  const navigate = Route.useNavigate()
  const rows = data.items
  const selected =
    rows.find((record) => record.sequence_number === selectedSequence) ??
    rows[0]

  function downloadExport() {
    const body = auditLogCsv(rows, data.signatures)
    const url = URL.createObjectURL(new Blob([body], { type: 'text/csv' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'phlo-audit-log.csv'
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <SettingsFrame
      header={
        <PageHeader
          crumbs={[{ label: 'Lakehouse', to: '/services' }]}
          title="Audit log"
          actions={
            <>
              <VerificationStatus verification={data.verification} />
              <Button
                variant="outline"
                className="h-10 lg:h-8"
                onClick={downloadExport}
              >
                <DownloadIcon /> Export
              </Button>
            </>
          }
        />
      }
    >
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto xl:flex-row xl:overflow-hidden">
        <section
          aria-label="Events"
          className="flex min-w-0 flex-1 flex-col xl:overflow-y-auto"
        >
          <AuditLogFilters data={data} />
          <div className="p-4 lg:px-5">
            <DataTable
              label="Events"
              stacks
              rows={rows}
              rowKey={(record) => record.sequence_number}
              isSelected={(record) =>
                record.sequence_number === selected?.sequence_number
              }
              empty="No events match these filters."
              columns={[
                {
                  key: 'when',
                  head: 'When',
                  width: '150px',
                  className: 'tabular-nums text-muted-foreground',
                  title: (record) => record.sealed_at,
                  cell: (record) => {
                    const date = new Date(record.sealed_at)
                    return `${formatDay(date)}, ${formatTime(date, record.sealed_at)}`
                  },
                },
                {
                  key: 'who',
                  head: 'Who',
                  width: '170px',
                  title: (record) =>
                    `${record.event.actor_subject} (${record.event.actor_type ?? 'unknown'})`,
                  cell: (record) => record.event.actor_subject,
                },
                {
                  key: 'what',
                  head: 'What',
                  phone: 'line',
                  title: (record) => record.event.action,
                  cell: (record) => (
                    <RowButton
                      aria-pressed={
                        record.sequence_number === selected?.sequence_number
                      }
                      onClick={() =>
                        setSelectedSequence(record.sequence_number)
                      }
                    >
                      {record.event.action}
                    </RowButton>
                  ),
                },
                {
                  key: 'on',
                  head: 'On',
                  kind: 'code',
                  phone: 'line',
                  className: 'text-muted-foreground',
                  title: (record) => record.event.resource_id ?? undefined,
                  cell: (record) =>
                    `${record.event.resource_type ?? 'resource'} · ${record.event.resource_id ?? '—'}`,
                },
                {
                  key: 'signature',
                  head: 'Signature',
                  width: '104px',
                  cell: (record) => (
                    <SignatureBadge
                      record={record}
                      label={signatureEvidence(record, data.signatures).label}
                    />
                  ),
                },
              ]}
              footer={
                data.next_after !== null || data.scan_truncated ? (
                  <>
                    <span>
                      Export includes the {rows.length} displayed records.
                      {data.scan_truncated
                        ? ' Search scan reached its 5,000-record budget.'
                        : ''}
                    </span>
                    {data.next_after !== null ? (
                      <Button
                        variant="outline"
                        onClick={() =>
                          void navigate({
                            search: (previous) => ({
                              ...previous,
                              after: data.next_after ?? undefined,
                            }),
                          })
                        }
                      >
                        Next page
                      </Button>
                    ) : null}
                  </>
                ) : null
              }
            />
          </div>
        </section>
        <aside
          aria-label="Selected event"
          aria-live="polite"
          className="flex shrink-0 flex-col gap-[18px] border-t border-line bg-raised px-4 py-5 xl:w-[340px] xl:overflow-y-auto xl:border-t-0 xl:border-l xl:px-[22px]"
        >
          {selected ? (
            <AuditDetail
              record={selected}
              signature={signatureEvidence(selected, data.signatures).signature}
            />
          ) : (
            <p className="m-0 text-[13.5px] text-muted-foreground">
              Select an event to inspect it.
            </p>
          )}
        </aside>
      </div>
    </SettingsFrame>
  )
}

function AuditLogFilters({
  data,
}: {
  data: {
    items: Array<AuditRecord>
    verification: { total_records: number }
  }
}) {
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const [customDates, setCustomDates] = React.useState(false)
  const [dateError, setDateError] = React.useState('')
  return (
    <>
      <div className="flex shrink-0 items-center gap-2 border-b border-line py-3 pl-4 lg:px-5">
        <div
          role="group"
          aria-label="Filter events"
          className="flex min-w-0 flex-1 gap-2 overflow-x-auto pr-4 [scrollbar-width:none] lg:pr-0"
        >
          <button
            type="button"
            aria-pressed={search.range === 'week'}
            className={cn(chip, search.range === 'week' ? chipOn : chipOff)}
            onClick={() =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  range: previous.range === 'week' ? 'all' : 'week',
                  after: undefined,
                }),
              })
            }
          >
            Last 7 days
          </button>
          <button
            type="button"
            aria-expanded={customDates}
            className={cn(chip, search.range === 'custom' ? chipOn : chipOff)}
            onClick={() => setCustomDates((value) => !value)}
          >
            {search.range === 'custom'
              ? `${search.from ?? 'Start'} – ${search.to ?? 'Today'}`
              : 'Date range'}
          </button>
          <FilterChip
            label="Actor"
            value={search.actor ?? ''}
            options={[
              ...new Set(
                data.items.map((record) => record.event.actor_subject),
              ),
            ]}
            onChange={(value) =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  actor: value || undefined,
                  after: undefined,
                }),
              })
            }
          />
          <FilterChip
            label="Action"
            value={search.action ?? ''}
            options={[
              ...new Set(data.items.map((record) => record.event.action)),
            ]}
            onChange={(value) =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  action: value || undefined,
                  after: undefined,
                }),
              })
            }
          />
          <button
            type="button"
            className={cn(chip, search.signed ? chipOn : chipOff)}
            aria-pressed={search.signed}
            onClick={() =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  signed: !previous.signed,
                  after: undefined,
                }),
              })
            }
          >
            Signed only
          </button>
        </div>
        <span
          className="ml-auto hidden shrink-0 text-[13px] text-muted-foreground sm:inline"
          aria-live="polite"
        >
          {data.items.length} shown ·{' '}
          {data.verification.total_records.toLocaleString('en-GB')} total
        </span>
      </div>
      {customDates ? (
        <form
          className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3"
          onSubmit={(event) => {
            event.preventDefault()
            const fields = new FormData(event.currentTarget)
            const from = String(fields.get('from') ?? '')
            const to = String(fields.get('to') ?? '')
            if (from && to && from > to) {
              setDateError('From must not be later than Through.')
              return
            }
            setDateError('')
            void navigate({
              search: (previous) => ({
                ...previous,
                range: 'custom',
                from: from || undefined,
                to: to || undefined,
                after: undefined,
              }),
            })
            setCustomDates(false)
          }}
        >
          <label className="flex flex-col gap-1 text-xs">
            From (UTC)
            <input
              name="from"
              type="date"
              defaultValue={search.from}
              className="h-9 rounded-md border border-input bg-card px-2"
              required
            />
          </label>
          <label className="flex flex-col gap-1 text-xs">
            Through (UTC)
            <input
              name="to"
              type="date"
              defaultValue={search.to}
              className="h-9 rounded-md border border-input bg-card px-2"
              required
            />
          </label>
          <Button type="submit" variant="outline">
            Apply dates
          </Button>
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              void navigate({
                search: (previous) => ({
                  ...previous,
                  range: 'all',
                  from: undefined,
                  to: undefined,
                  after: undefined,
                }),
              })
              setCustomDates(false)
            }}
          >
            Clear dates
          </Button>
          {dateError ? (
            <p role="alert" className="m-0 w-full text-xs text-bad-text">
              {dateError}
            </p>
          ) : null}
        </form>
      ) : null}
    </>
  )
}

function VerificationStatus({
  verification,
}: {
  verification: {
    valid: boolean
    total_records: number
    first_invalid_sequence: number | null
    error_message: string | null
  }
}) {
  return verification.valid ? (
    <span className="flex items-center gap-1.5 text-[13px] text-ok-text">
      <ShieldCheckIcon className="size-3.5" aria-hidden /> Hash chain verified
      now
    </span>
  ) : (
    <span className="flex items-center gap-1.5 text-[13px] text-bad-ink">
      <ShieldAlertIcon className="size-3.5" aria-hidden /> Verification failed
      at #{verification.first_invalid_sequence ?? 'unknown'}
      {verification.error_message ? `: ${verification.error_message}` : ''}
    </span>
  )
}

function SignatureBadge({
  record,
  label,
}: {
  record: AuditRecord
  label: string
}) {
  if (label)
    return (
      <Badge variant={label === 'Linked' ? 'neutral' : 'ok'}>{label}</Badge>
    )
  return record.event.decision === 'deny' ? (
    <Badge variant="bad">Refused</Badge>
  ) : null
}

function FilterChip({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: string
  options: Array<string>
  onChange: (value: string) => void
}) {
  if (value)
    return (
      <span className={cn(chip, chipOn, 'cursor-default gap-1 pr-1')}>
        {label}: {value}
        <button
          type="button"
          aria-label={`Clear ${label.toLowerCase()} filter`}
          onClick={() => onChange('')}
          className="flex size-7 cursor-pointer items-center justify-center rounded-full hover:bg-background/20 lg:size-5"
        >
          <XIcon className="size-3" />
        </button>
      </span>
    )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={cn(chip, chipOff)}>
        <PlusIcon className="size-3" aria-hidden /> {label}
        <ChevronDownIcon className="size-3 text-muted-foreground" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        {options.map((option) => (
          <DropdownMenuItem key={option} onClick={() => onChange(option)}>
            {option}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function formatTime(date: Date, fallback: string) {
  return Number.isNaN(date.valueOf())
    ? fallback
    : date.toLocaleTimeString('en-GB', {
        hour: '2-digit',
        minute: '2-digit',
        timeZone: 'UTC',
      })
}
function formatDay(date: Date) {
  return Number.isNaN(date.valueOf())
    ? 'Unknown date'
    : date.toLocaleDateString('en-GB', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      })
}

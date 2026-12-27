/** What people and services did, in a log that shows when someone has changed it. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { DownloadIcon, ShieldAlertIcon, ShieldCheckIcon } from 'lucide-react'
import { z } from 'zod'
import { getAuditLog } from '@/lib/data/api/admin'
import { auditLogCsv, signatureEvidence } from '@/lib/audit-log'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { counted, number } from '@/lib/words'
import { AdminsOnly } from '@/components/host/admins-only'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { AuditDetail } from '@/components/settings/audit-detail'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Labelled } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { Segmented } from '@/components/ui/toggle-group'
import type { AuditRecord } from '@/lib/data/api/admin'
import type { Column } from '@/components/ui/table'

export const Route = createFileRoute('/_app/settings/audit-log')({
  validateSearch: z.object({
    range: z.enum(['week', 'all', 'custom']).default('week'),
    from: z.iso.date().optional(),
    to: z.iso.date().optional(),
    actor: z.string().optional(),
    action: z.string().optional(),
    signed: z.boolean().default(false),
    /** Only events older than this one. */
    before: z.number().int().positive().optional().catch(undefined),
    /** The event beside the list. */
    pick: z.number().int().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({
    range: search.range,
    from: search.from,
    to: search.to,
    actor: search.actor,
    action: search.action,
    signed: search.signed,
    before: search.before,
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
        before: deps.before,
      },
    })
  },
  head: () => ({ meta: [{ title: 'Audit log · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: AuditLogPage,
})

type AuditSearch = Partial<ReturnType<typeof Route.useSearch>>
type Page = NonNullable<Awaited<ReturnType<typeof getAuditLog>>>

function save(page: Page) {
  const body = auditLogCsv(page.items, page.signatures)
  const url = URL.createObjectURL(new Blob([body], { type: 'text/csv' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'phlo-audit-log.csv'
  link.click()
  URL.revokeObjectURL(url)
}

const columns = (
  zone: string,
  signatures: Page['signatures'],
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<AuditRecord>> => [
  {
    key: 'when',
    head: 'When',
    width: '112px',
    className: 'text-muted-foreground tabular-nums',
    title: (record) => record.sealed_at,
    cell: (record) => dayAndClock(record.sealed_at, zone),
  },
  {
    key: 'who',
    head: 'Who',
    width: '108px',
    title: ({ event }) => event.actor_subject,
    cell: ({ event }) => event.actor_subject,
  },
  {
    key: 'what',
    head: 'What',
    width: '140px',
    phone: 'line',
    title: ({ event }) => event.action,
    cell: (record) => (
      <RowButton
        onClick={() => onPick(String(record.sequence_number))}
        aria-current={
          String(record.sequence_number) === picked ? 'true' : undefined
        }
        className="font-mono text-[12.5px]"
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
    title: ({ event }) => event.resource_id ?? undefined,
    cell: ({ event }) => event.resource_id ?? event.resource_type,
  },
  {
    key: 'signature',
    head: 'Signed',
    width: '88px',
    cell: (record) => {
      const { label } = signatureEvidence(record, signatures)
      if (label)
        return (
          <Badge variant={label === 'Linked' ? 'neutral' : 'ok'}>{label}</Badge>
        )
      return record.event.decision === 'deny' ? (
        <Badge variant="bad">Refused</Badge>
      ) : null
    },
  },
]

function AuditLogPage() {
  const page = Route.useLoaderData()
  return page ? (
    <AuditLog page={page} />
  ) : (
    <AdminsOnly page="Audit log" title="Only admins read the audit log">
      It says what each person and service did.
    </AdminsOnly>
  )
}

function AuditLog({ page }: { page: Page }) {
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const { items, signatures, verification, next_before: older } = page
  const { pick, range } = search
  const set = (change: AuditSearch, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...change }),
      replace,
      resetScroll: false,
    })
  const narrow = (change: AuditSearch) =>
    set({ before: undefined, pick: undefined, ...change })
  const open = (id: string) => set({ pick: Number(id) }, pick !== undefined)
  const picking = usePicked(
    items,
    (record) => String(record.sequence_number),
    pick === undefined ? undefined : String(pick),
    open,
  )
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Lakehouse', to: '/services' }]}
        title="Audit log"
        views={
          <Segmented
            aria-label="How far back to look"
            value={range}
            onValueChange={(chosen) => narrow({ range: chosen })}
            options={[
              { value: 'week', label: '7 days' },
              { value: 'all', label: 'All' },
              { value: 'custom', label: 'Between two days' },
            ]}
          />
        }
        meta={counted(page.total, 'event')}
        actions={
          <>
            {verification.total_records ? (
              <Unchanged verification={verification} />
            ) : null}
            <Button
              variant="outline"
              title="Save the events in this list as a CSV file"
              onClick={() => save(page)}
            >
              <DownloadIcon /> Save as CSV
            </Button>
          </>
        }
      />
      <Split
        name="audit-log"
        side="detail"
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <>
            {range === 'custom' ? (
              <Between search={search} onPick={narrow} />
            ) : null}
            {page.recording ? null : <NotRecording />}
            <Filters page={page} search={search} onPick={narrow} />
            <DataTable
              label="Events"
              frameless
              stacks
              rows={items}
              rowKey={(record) => record.sequence_number}
              isSelected={(record) => record === picking.row}
              columns={columns(zone, signatures, picking.id, open)}
              empty={
                verification.total_records
                  ? 'No event matches.'
                  : 'Nothing is recorded yet.'
              }
            />
            {older !== null || search.before !== undefined ? (
              <ListPad className="flex items-center gap-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={search.before === undefined}
                  onClick={() => narrow({})}
                >
                  Back to the newest
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={older === null}
                  onClick={() => narrow({ before: older ?? undefined })}
                >
                  Older
                </Button>
              </ListPad>
            ) : null}
          </>
        }
        detail={
          picking.row ? (
            <AuditDetail
              key={picking.row.sequence_number}
              record={picking.row}
              signature={signatureEvidence(picking.row, signatures).signature}
              zone={zone}
              previous={picking.previous}
              next={picking.next}
              onBack={() => set({ pick: undefined })}
            />
          ) : undefined
        }
      />
    </>
  )
}

/** An empty log says nothing about what happened while nobody wrote it down. */
function NotRecording() {
  return (
    <Notice tone="warn" strip>
      phlo is not recording now, so what happens does not show here. Turn on
      “Record every refusal and every change” in{' '}
      <Link
        to="/settings"
        search={(previous) => ({ env: previous.env, show: 'security' })}
        className="underline"
      >
        Settings
      </Link>
      .
    </Notice>
  )
}

const values = (found: Array<string>, chosen: string | undefined) =>
  [...new Set(chosen ? [chosen, ...found] : found)]
    .sort()
    .map((value) => ({ value, label: value }))

function Filters({
  page,
  search,
  onPick,
}: {
  page: Page
  search: AuditSearch
  onPick: (next: AuditSearch) => void
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-3 py-1.5">
      <Select
        aria-label="Who"
        className="w-[190px]"
        value={search.actor ?? ''}
        onValueChange={(actor) => onPick({ actor: actor || undefined })}
        options={[
          { value: '', label: 'Everyone' },
          ...values(page.actors, search.actor),
        ]}
      />
      <Select
        aria-label="What"
        className="w-[220px]"
        value={search.action ?? ''}
        onValueChange={(action) => onPick({ action: action || undefined })}
        options={[
          { value: '', label: 'Everything they did' },
          ...values(page.actions, search.action),
        ]}
      />
      <CheckLine
        checked={search.signed ?? false}
        onCheckedChange={(signed) => onPick({ signed })}
      >
        Only what was signed
      </CheckLine>
    </div>
  )
}

function Between({
  search,
  onPick,
}: {
  search: AuditSearch
  onPick: (next: AuditSearch) => void
}) {
  const [error, setError] = React.useState('')
  return (
    <form
      className="flex shrink-0 flex-wrap items-end gap-2 border-b border-line px-3 py-2"
      onSubmit={(event) => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        const from = String(fields.get('from') ?? '')
        const to = String(fields.get('to') ?? '')
        const backwards = Boolean(from && to && from > to)
        setError(
          backwards ? 'The first day has to be before the last one.' : '',
        )
        if (!backwards) onPick({ from: from || undefined, to: to || undefined })
      }}
    >
      <Labelled label="First day (UTC)">
        <Input name="from" type="date" defaultValue={search.from} required />
      </Labelled>
      <Labelled label="Last day (UTC)">
        <Input name="to" type="date" defaultValue={search.to} required />
      </Labelled>
      <Button type="submit" variant="outline">
        Show
      </Button>
      {error ? (
        <Said tone="bad" className="w-full">
          {error}
        </Said>
      ) : null}
    </form>
  )
}

/** Each event holds the hash of the one before, so a change to an old one shows. */
function Unchanged({ verification }: { verification: Page['verification'] }) {
  const { valid, first_invalid_sequence: at, error_message: why } = verification
  return valid ? (
    <span
      className="hidden items-center gap-1.5 text-[13px] text-ok-text @min-[40rem]/page:flex"
      title="phlo checked every event just now"
    >
      <ShieldCheckIcon className="size-3.5" aria-hidden /> Nobody has changed it
    </span>
  ) : (
    <span className="flex items-center gap-1.5 text-[13px] text-bad-ink">
      <ShieldAlertIcon className="size-3.5" aria-hidden />
      {at === null
        ? 'phlo could not check it'
        : `Changed from event ${number(at)} on`}
      {why ? `. ${why}` : ''}
    </span>
  )
}

/** Everything runs and services wrote. What is unusual comes first, and repeats are counted. */
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getActivityLogs } from '@/lib/data/api/activity'
import { logBars, logTicks } from '@/lib/marks'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, listed, number, sentence } from '@/lib/words'
import {
  LogPane,
  LogRows,
  lineRows,
  unusualRows,
} from '@/components/activity/log-list'
import { LogLines, plainLines } from '@/components/activity/run-lines'
import { SearchBox } from '@/components/activity/search-box'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { ColumnBars } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import type { ActivityLogs } from '@/lib/data/api/activity'

const rangeSchema = z.enum(['6h', '24h', '3d'])
const hoursIn = { '6h': 6, '24h': 24, '3d': 72 }
const words = {
  '6h': 'in the last 6 hours',
  '24h': 'in the last 24 hours',
  '3d': 'in the last 3 days',
}
const firstEntries = 200
const mostEntries = 1000

const searchSchema = z.object({
  range: rangeSchema.catch('6h').default('6h'),
  q: z.string().optional(),
  domain: z.string().optional(),
  service: z.string().optional(),
  show: z.enum(['unusual', 'everything']).catch('unusual').default('unusual'),
  more: z.boolean().optional().catch(undefined),
  /** The line beside the list. */
  pick: z.string().optional().catch(undefined),
})
type LogsSearch = Partial<z.infer<typeof searchSchema>>

export const Route = createFileRoute('/_app/logs')({
  validateSearch: searchSchema,
  loaderDeps: ({ search: { env, range, q, domain, service, more } }) => ({
    env,
    range,
    q,
    domain,
    service,
    more,
  }),
  loader: ({ deps: { range, more, ...filter } }) =>
    getActivityLogs({
      data: {
        ...filter,
        hours: hoursIn[range],
        limit: more ? mostEntries : firstEntries,
      },
    }),
  head: () => ({ meta: [{ title: 'Logs · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: LogsPage,
})

function LogsPage() {
  const logs = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(30)
  const { env, range, pick } = search
  // A search looks through everything: what someone types is often an ordinary line.
  const everything = search.show === 'everything' || Boolean(search.q)
  const set = (next: LogsSearch, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace,
      resetScroll: false,
    })
  const narrow = (next: LogsSearch) => set({ pick: undefined, ...next })
  const open = (id: string) => set({ pick: id }, pick !== undefined)
  // Nothing learns the lines of a service that runs as a process, so its file is shown.
  const file = everything && logs.file_lines.length > 0
  const rows = everything ? (file ? [] : lineRows(logs)) : unusualRows(logs)
  const picking = usePicked(rows, ({ id }) => id, pick, open)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title="Logs"
        meta={
          file
            ? `The last ${counted(logs.lines, 'line')} of its log`
            : everything
              ? `${counted(logs.lines, 'line')} ${words[range]}`
              : sentence(words[range])
        }
        views={
          <Segmented
            aria-label="Which lines to show"
            value={everything ? 'everything' : 'unusual'}
            onValueChange={(show) =>
              narrow({ show, q: show === 'unusual' ? undefined : search.q })
            }
            options={[
              {
                value: 'unusual',
                label: `Unusual ${number(logs.unusual.length)}`,
              },
              { value: 'everything', label: 'Everything' },
            ]}
          />
        }
        actions={
          <Segmented
            aria-label="How far back to look"
            value={range}
            onValueChange={(next) => narrow({ range: next, more: undefined })}
            options={[
              { value: '6h', label: '6 hours' },
              { value: '24h', label: '24 hours' },
              { value: '3d', label: '3 days' },
            ]}
          />
        }
      />
      <Split
        name="logs"
        side="detail"
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <>
            <Over logs={logs} zone={zone} />
            <Filters logs={logs} search={search} onPick={narrow} />
            {file ? (
              <div className="py-1.5">
                <LogLines
                  label={`Newest lines of ${search.service ?? 'the service'}`}
                  lines={plainLines(logs.file_lines)}
                  zone={zone}
                  wraps
                />
              </div>
            ) : (
              <LogRows
                label={everything ? 'Log lines' : 'Unusual'}
                rows={rows}
                zone={zone}
                now={logs.observed_at}
                picked={picking.id}
                onPick={open}
                empty={
                  everything
                    ? 'No line matches.'
                    : 'Everything wrote what it usually does.'
                }
              />
            )}
            <Rest
              logs={logs}
              everything={everything}
              onMore={search.more ? undefined : () => set({ more: true })}
            />
          </>
        }
        detail={
          picking.row ? (
            <LogPane
              key={picking.row.id}
              env={env}
              row={picking.row}
              zone={zone}
              now={logs.observed_at}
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

/** What is not in the list, and why. */
function Rest({
  logs,
  everything,
  onMore,
}: {
  logs: ActivityLogs
  everything: boolean
  onMore?: () => void
}) {
  const left = everything && logs.entry_count > logs.entries.length
  return (
    <>
      {left && onMore ? (
        <Button variant="more" onClick={onMore}>
          Show more of the {number(logs.entry_count)} different lines
        </Button>
      ) : null}
      <Said className="px-3 py-2">
        {left && !onMore
          ? `These are the newest ${number(logs.entries.length)} of ${number(logs.entry_count)} different lines. Search to find the others. `
          : ''}
        {everything
          ? 'Lines that say the same thing are counted, not repeated. phlo keeps one example of each kind of line a service writes. The whole log of a run is on its page.'
          : 'phlo learns what each run and service usually writes, and hides the ordinary lines. Choose Everything to see them.'}
        {logs.learning.length
          ? ` It has watched ${listed(logs.learning)} for less than an hour, so it does not know ${logs.learning.length === 1 ? 'its' : 'their'} ordinary lines yet.`
          : ''}
      </Said>
    </>
  )
}

/** How many lines there were over the time looked at, and how many of them were errors. */
function Over({ logs, zone }: { logs: ActivityLogs; zone: string }) {
  if (!logs.buckets.length) return null
  const errors = logs.buckets.reduce((sum, bucket) => sum + bucket.errors, 0)
  const steps = { since: logs.since, seconds: logs.bucket_seconds }
  return (
    <ListPad className="border-b border-line">
      <ColumnBars
        label={`Lines over time, with ${counted(errors, 'error')}`}
        tone="quiet"
        className="h-8"
        bars={logBars(logs.buckets, steps, zone)}
        ticks={logTicks(logs.buckets.length, steps, zone)}
      />
    </ListPad>
  )
}

function Filters({
  logs,
  search,
  onPick,
}: {
  logs: ActivityLogs
  search: LogsSearch
  onPick: (next: LogsSearch) => void
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
      <SearchBox
        value={search.q ?? ''}
        placeholder="Search every line, or a table’s name"
        onChange={(q) => onPick({ q: q || undefined, more: undefined })}
        className="w-full min-w-40 @min-[40rem]/page:flex-1"
      />
      <Select
        aria-label="Domain"
        className="w-[132px]"
        value={search.domain ?? ''}
        onValueChange={(domain) =>
          onPick({ domain: domain || undefined, service: undefined })
        }
        options={[
          { value: '', label: 'Every domain' },
          ...logs.domains.map((domain) => ({
            value: domain,
            label: domain,
          })),
        ]}
      />
      <Select
        aria-label="Service"
        className="w-[142px]"
        value={search.service ?? ''}
        onValueChange={(service) =>
          onPick({ service: service || undefined, domain: undefined })
        }
        options={[
          { value: '', label: 'Every service' },
          ...logs.services.map((service) => ({
            value: service,
            label: service,
          })),
        ]}
      />
    </div>
  )
}

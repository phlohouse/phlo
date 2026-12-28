/** What a load is called, how it went, and everything phlo kept about it. */
import { Link } from '@tanstack/react-router'
import { useJobName } from '@/components/pipelines/job-name'
import { moment } from '@/lib/time'
import { number, sentence, tableName } from '@/lib/words'
import { StateMark } from '@/components/ui/marks'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Block, PickHeader } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { MarkTone } from '@/components/ui/marks'
import type { Column } from '@/components/ui/table'
import type { LoadObservation } from '@/lib/data/api/loads'

const loadName = (item: LoadObservation) => item.upload_filename ?? item.name

export const loadState = (status: string) =>
  sentence(status.replace(/^run_/, '').replaceAll('_', ' ')).replace(
    /^(Success|Failure)$/,
    (word) => (word === 'Success' ? 'Loaded' : 'Failed'),
  )

function toneOf(status: string): MarkTone {
  if (status === 'loaded' || status === 'run_success') return 'ok'
  return /fail|cancel/.test(status) ? 'bad' : 'none'
}

function size(bytes: number | null) {
  if (bytes === null) return 'Not known'
  if (bytes < 1024) return `${number(bytes)} B`
  return bytes < 1024 * 1024
    ? `${(bytes / 1024).toFixed(1)} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

const at = (time: string | null | undefined, zone: string, now: string) =>
  time ? moment(time, zone, now) : 'Not known'

const columns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<LoadObservation>> => [
  {
    key: 'name',
    head: 'File or run',
    title: loadName,
    className: '@max-two/page:flex-1',
    cell: (item) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={toneOf(item.status)} />
        <RowButton
          onClick={() => onPick(item.id)}
          aria-current={item.id === picked ? 'true' : undefined}
          className="font-mono text-[12.5px]"
        >
          {loadName(item)}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'state',
    head: 'How it went',
    width: '104px',
    className: (item) =>
      toneOf(item.status) === 'bad' ? 'text-bad-text' : 'text-muted-foreground',
    cell: (item) => loadState(item.status),
  },
  {
    key: 'source',
    head: 'Comes from',
    width: '18%',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: ({ source }) => source,
    cell: ({ source }) => source,
  },
  {
    key: 'into',
    head: 'Into',
    width: '20%',
    kind: 'code',
    phone: 'hide',
    title: ({ relation }) => relation ?? undefined,
    cell: ({ relation }) => relation ?? 'Not known',
  },
  {
    key: 'rows',
    head: 'Rows',
    width: '72px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: ({ rows }) => (rows === null ? null : number(rows)),
  },
  {
    key: 'when',
    head: 'When',
    width: '104px',
    className: 'text-muted-foreground',
    cell: ({ observed_at }) => at(observed_at, zone, now),
  },
]

export function LoadRows({
  rows,
  zone,
  now,
  picked,
  onPick,
}: {
  rows: Array<LoadObservation>
  zone: string
  now: string
  picked: string | undefined
  onPick: (id: string) => void
}) {
  return (
    <DataTable
      label="Loads"
      frameless
      stacks
      rows={rows}
      rowKey={({ id }) => id}
      isSelected={({ id }) => id === picked}
      columns={columns(zone, now, picked, onPick)}
      empty="No load matches."
    />
  )
}

export function LoadPane({
  env,
  item,
  zone,
  now,
  ...steps
}: Steps & { env: string; item: LoadObservation; zone: string; now: string }) {
  const nameOf = useJobName()
  const quiet = buttonVariants({ variant: 'outline' })
  const run = item.evidence_kind === 'ingestion_run'
  const kept: Array<[string, string | number | null | undefined]> = [
    ['Run', item.run_id],
    ['Job', item.job_id && nameOf(item.job_id)],
    ['Branch', item.ref],
    ['Commit', item.ref_hash],
    ['Snapshot', item.snapshot_id],
    ['Checksum', item.checksum],
    ['Review', item.review_version],
    ['Recipe', item.recipe_digest],
  ]
  return (
    <>
      <PickHeader
        mark={<StateMark tone={toneOf(item.status)} />}
        title={loadName(item)}
        code
        {...steps}
        actions={
          <>
            {item.upload_id ? (
              <Link
                to="/sources"
                search={{ env, tab: 'upload', upload: item.upload_id }}
                className={quiet}
              >
                Open the file
              </Link>
            ) : null}
            {run && item.run_id ? (
              <Link
                to="/runs/$runId"
                params={{ runId: item.run_id }}
                search={{ env }}
                className={quiet}
              >
                Open the run
              </Link>
            ) : null}
            <Link
              to="/assets/$assetId"
              params={{ assetId: item.asset_id }}
              search={{ env }}
              className={quiet}
            >
              Open the table
            </Link>
          </>
        }
      >
        {item.detail}
      </PickHeader>
      <FactStrip
        items={[
          ['How it went', loadState(item.status)],
          ['Rows', item.rows === null ? 'Not known' : number(item.rows)],
          ['Into', tableName(item.relation ?? item.asset_id)],
          ['Comes from', item.source],
        ]}
      />
      <Block title={run ? 'The run' : 'The file'}>
        <Facts
          keyWidth={104}
          items={
            run
              ? [
                  ['Started', at(item.run_started_at, zone, now)],
                  ['Ended', at(item.run_ended_at, zone, now)],
                ]
              : [
                  ['Uploaded by', item.upload_actor ?? 'Not known'],
                  ['Uploaded', at(item.upload_created_at, zone, now)],
                  ['Loaded', at(item.observed_at, zone, now)],
                  ['Size', size(item.byte_count)],
                ]
          }
        />
      </Block>
      <Block title="To trace it">
        <Facts
          keyWidth={104}
          items={kept.flatMap(([name, value]) =>
            value === null || value === undefined
              ? []
              : [
                  [
                    name,
                    <span key={name} className="font-mono text-[12px]">
                      {value}
                    </span>,
                  ] as const,
                ],
          )}
        />
      </Block>
    </>
  )
}

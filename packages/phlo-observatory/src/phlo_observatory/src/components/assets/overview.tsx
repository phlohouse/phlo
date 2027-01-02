/** How a table is doing and what is in it: beside the list of tables, and on its own page. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  checksOf,
  freshness,
  hiddenHere,
  inSql,
  isBookkeeping,
  masksOf,
  rightness,
  size,
} from '@/lib/table-facts'
import { rowsTitle } from '@/lib/marks'
import { moment, useTimeZone } from '@/lib/time'
import { JobName } from '@/components/jobs/job-name'
import { counted, number } from '@/lib/words'
import { ColumnProfile } from '@/components/assets/column-profile'
import { ExactRowCount } from '@/components/assets/exact-count'
import {
  CheckLines,
  ColumnTable,
  LoadMarks,
  NearLines,
  RowsByLoad,
  nearCount,
} from '@/components/assets/parts'
import { HiddenNotice, SampleRows } from '@/components/assets/rows'
import { LateAfterOf } from '@/components/assets/late-after'
import { WhatItIs } from '@/components/assets/said'
import { TableDomain } from '@/components/assets/table-domain'
import { OwnerOf } from '@/components/assets/table-owner'
import { OldInputs } from '@/components/assets/turned-off'
import { Mono, toneText } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  Block,
  BlockPair,
  ListPad,
  ListStrip,
  PickHeader,
  Split,
  usePicked,
} from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import type { TableParts } from '@/components/assets/parts'
import type { Fact as NamedFact } from '@/components/ui/facts'
import type { Fact } from '@/lib/table-facts'
import type { ApiAssetDetail } from '@/lib/data/api/assets'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env, Tone } from '@/lib/data/types'

type OverviewProps = {
  asset: ApiAssetDetail
  about: TableAbout
  parts: TableParts
  env: Env
  /** Opens another part of the table's page. */
  onTab: (tab: 'checks' | 'columns' | 'lineage' | 'access') => void
  onAddCheck: (() => void) | null
}

// Good news is in the text colour. Only what is wrong stands out.
const says = (tone: Tone) => (tone === 'ok' ? '' : toneText[tone])

const FactWords = ({ fact }: { fact: Fact }) => (
  <span className={says(fact.tone)} title={fact.more}>
    {fact.words}
  </span>
)

const unread: Fact = {
  tone: 'neutral',
  words: 'Not known',
  more: 'Its checks could not be read',
}

function useAnswers({ about, parts }: OverviewProps, zone: string) {
  const now = about.observed_at
  const { checks } = parts
  return {
    fresh: freshness(about, zone, now),
    right: checks.value
      ? rightness(checksOf(checks.value), zone, now)
      : checks.pending
        ? { ...unread, words: '…' }
        : unread,
  }
}

/** "982,441, 88 MB" */
const amounts = (asset: ApiAssetDetail) =>
  [
    asset.row_count == null ? '' : number(asset.row_count),
    asset.size_bytes == null ? '' : size(asset.size_bytes),
  ]
    .filter(Boolean)
    .join(', ')

const DomainOf = ({ env, asset }: { env: Env; asset: ApiAssetDetail }) => (
  <TableDomain
    env={env}
    table={asset.id}
    domain={asset.domain}
    said={asset.domain_said}
  />
)

/** Said where the rows would be of something that names no table. */
export const unknownTable =
  'phlo doesn’t know which table in the lakehouse this is, so it can’t show its rows.'

function Rows({ asset, about, parts, env }: OverviewProps) {
  const quiet = !asset.relation
    ? unknownTable
    : !about.table.updated_at
      ? 'Nothing yet. Its rows show up here once it has loaded.'
      : parts.rows.error
        ? `Its rows could not be read. ${parts.rows.error}`
        : null
  if (quiet)
    return (
      <Block title="What’s in it">
        <Said data-check={parts.rows.error ? 'unread' : undefined}>
          {quiet}
        </Said>
      </Block>
    )
  const hidden = hiddenHere(parts.access.value, asset.columns)
  // The rows wait for who may see what, so that a hidden value never looks like an empty one.
  return parts.rows.value && !parts.access.pending ? (
    <>
      {hidden ? (
        <ListPad>
          <HiddenNotice hidden={hidden} />
        </ListPad>
      ) : null}
      <SampleRows
        key={asset.id}
        env={env}
        asset={asset}
        first={parts.rows.value}
        hidden={hidden}
      />
    </>
  ) : (
    <Block title="What’s in it">
      <Ready
        read={{ value: null, error: null, pending: true, failing: false }}
        lines={6}
      >
        {() => null}
      </Ready>
    </Block>
  )
}

/** The pane beside the list of tables. */
export function OverviewPane(
  props: OverviewProps & { onOpen: (id: string) => void },
) {
  const { asset, about, parts, env, onTab, onAddCheck, onOpen } = props
  const zone = useTimeZone()
  const { fresh, right } = useAnswers(props, zone)
  const { table, stopped_by: stop, observed_at: now } = about
  const map = parts.map.value
  return (
    <>
      <FactStrip
        items={[
          [
            'Is it up to date?',
            <React.Fragment key="fresh">
              <FactWords fact={fresh} /> <LateAfterOf env={env} about={about} />
            </React.Fragment>,
          ],
          ['Is it right?', <FactWords key="right" fact={right} />],
          ['Domain', <DomainOf key="domain" env={env} asset={asset} />],
          ['Owner', <OwnerOf key="owner" env={env} about={about} />],
          ['Rows and size', amounts(asset) || 'Not known'],
        ]}
      />
      {stop ? (
        <Said tone="bad" className="border-b border-line px-3 py-1.5">
          Why:{' '}
          <Link
            to="/runs/causes/$causeId"
            params={{ causeId: stop.reason_id }}
            search={{ env }}
          >
            {stop.title}
          </Link>
        </Said>
      ) : null}
      <OldInputs from={map?.built_from[0]?.tables} />
      <BlockPair>
        <Block title={rowsTitle(table.loads)}>
          <RowsByLoad table={table} zone={zone} now={now} />
        </Block>
        <Block
          title="Checks"
          aside={
            onAddCheck ? (
              <Button variant="link" onClick={onAddCheck}>
                Add one
              </Button>
            ) : null
          }
        >
          <Ready read={parts.checks}>
            {(checks) => (
              <CheckLines
                checks={checks}
                most={5}
                onAll={() => onTab('checks')}
              />
            )}
          </Ready>
        </Block>
      </BlockPair>
      <BlockPair>
        <Block title="Built from">
          <Ready read={parts.map}>
            {(near) => (
              <NearLines
                label="Built from"
                step={near.built_from[0]}
                map={near}
                env={env}
                zone={zone}
                none={fromWords(asset)}
                onOpen={onOpen}
              />
            )}
          </Ready>
        </Block>
        <Block
          title="Used by"
          aside={map?.depends ? `${number(map.depends)} in all` : null}
        >
          <Ready read={parts.map}>
            {(near) => (
              <NearLines
                label="Used by"
                step={near.direct}
                map={near}
                env={env}
                zone={zone}
                none="Nothing is built from it yet."
                onOpen={onOpen}
              />
            )}
          </Ready>
        </Block>
      </BlockPair>
      <Block
        title="Columns"
        flush
        aside={
          <Button variant="link" onClick={() => onTab('columns')}>
            {number(
              asset.columns.filter((column) => !isBookkeeping(column)).length,
            )}{' '}
            in all
          </Button>
        }
      >
        <ColumnTable asset={asset} rows={parts.rows.value} />
      </Block>
      <Rows {...props} />
    </>
  )
}

const fromWords = (asset: ApiAssetDetail) =>
  asset.source_name
    ? `Straight from its source, ${asset.source_name}.`
    : 'No other table.'

/** The table's own page: everything about it on the left, and its rows or one column on the right. */
export function OverviewPage({
  jobs,
  column: chosen,
  onColumn,
  ...props
}: OverviewProps & {
  jobs: Array<string>
  column?: string
  onColumn: (name: string | undefined) => void
}) {
  const { asset, about, parts, env, onTab, onAddCheck } = props
  const zone = useTimeZone()
  const map = parts.map.value
  const own = asset.columns.filter((column) => !isBookkeeping(column))
  const picking = usePicked(own, ({ name }) => name, chosen, onColumn)
  const column = chosen && asset.relation ? picking.row : undefined
  const rows = <Rows {...props} />
  const count = (step: Parameters<typeof nearCount>[0]) =>
    map && nearCount(step) ? number(nearCount(step)) : null
  return (
    <Split
      name="table"
      picked={column !== undefined}
      list={
        <>
          <PickHeader title="How it is doing">
            <WhatItIs env={env} table={asset.id} text={asset.description} />
          </PickHeader>
          <State {...props} jobs={jobs} />
          <ListStrip title="Columns">{number(own.length)}</ListStrip>
          <ColumnTable
            asset={asset}
            rows={parts.rows.value}
            picked={column?.name}
            onPick={asset.relation ? onColumn : undefined}
          />
          <ListStrip title="Checks">
            {onAddCheck ? (
              <Button variant="link" onClick={onAddCheck}>
                Add one
              </Button>
            ) : null}
          </ListStrip>
          <Padded read={parts.checks}>
            {(checks) => (
              <CheckLines checks={checks} lined onAll={() => onTab('checks')} />
            )}
          </Padded>
          <ListStrip title="Built from">{count(map?.built_from[0])}</ListStrip>
          <OldInputs from={map?.built_from[0]?.tables} />
          <Padded read={parts.map}>
            {(near) => (
              <NearLines
                label="Built from"
                step={near.built_from[0]}
                map={near}
                env={env}
                zone={zone}
                lined
                none={fromWords(asset)}
              />
            )}
          </Padded>
          <ListStrip title="Used by">{count(map?.direct)}</ListStrip>
          <Padded read={parts.map}>
            {(near) => (
              <NearLines
                label="Used by"
                step={near.direct}
                map={near}
                env={env}
                zone={zone}
                lined
                none="Nothing is built from it yet."
              />
            )}
          </Padded>
        </>
      }
      detail={
        column && asset.relation ? (
          <>
            <ColumnProfile
              key={column.name}
              env={env}
              asset={asset}
              sql={inSql(asset.relation)}
              column={column}
              checks={parts.checks.value}
              previous={picking.previous}
              next={picking.next}
              onBack={() => onColumn(undefined)}
              actions={
                <Button variant="outline" onClick={() => onColumn(undefined)}>
                  Close
                </Button>
              }
            />
            {rows}
          </>
        ) : (
          <>
            <Block title={rowsTitle(about.table.loads)}>
              <RowsByLoad
                table={about.table}
                zone={zone}
                now={about.observed_at}
              />
            </Block>
            {rows}
          </>
        )
      }
    />
  )
}

/** An answer that brings its own edges, with room around it while it is on its way. */
function Padded<T>(props: React.ComponentProps<typeof Ready<T>>) {
  return props.read.value === null ? (
    <ListPad>
      <Ready {...props} />
    </ListPad>
  ) : (
    <Ready {...props} />
  )
}

function State(props: OverviewProps & { jobs: Array<string> }) {
  const { asset, about, parts, env, onTab } = props
  const zone = useTimeZone()
  const now = about.observed_at
  const { fresh, right } = useAnswers(props, zone)
  const { stopped_by: stop, next_at: next } = about
  const items: Array<NamedFact | null> = [
    [
      'Up to date?',
      <span key="fresh" className={says(fresh.tone)}>
        {fresh.words}
        <span className="text-text-3">. {fresh.more}.</span>{' '}
        <LateAfterOf env={env} about={about} />
      </span>,
    ],
    stop
      ? [
          'Why',
          <Link
            key="why"
            to="/runs/causes/$causeId"
            params={{ causeId: stop.reason_id }}
            search={{ env }}
          >
            {stop.title}
          </Link>,
        ]
      : null,
    [
      'Last 24 loads',
      <span key="loads" className="flex h-5 items-center">
        <LoadMarks table={about.table} zone={zone} now={now} />
      </span>,
    ],
    ['Right?', <FactWords key="right" fact={right} />],
    ['Domain', <DomainOf key="domain" env={env} asset={asset} />],
    ['Owner', <OwnerOf key="owner" env={env} about={about} />],
    next ? ['Next load', moment(next, zone, now)] : null,
    ...details(asset, about.table.state !== 'never_loaded', env, props.jobs),
    parts.files.value
      ? ['Its files', <Files key="files" env={env} table={parts.files.value} />]
      : null,
    asset.relation
      ? [
          'Who can see it',
          <Seen
            key="seen"
            asset={asset}
            parts={parts}
            onAll={() => onTab('access')}
          />,
        ]
      : null,
  ]
  return (
    <>
      <ListStrip title="State" />
      <ListPad>
        <Facts
          keyWidth={102}
          items={items.filter((item): item is NamedFact => item !== null)}
        />
      </ListPad>
    </>
  )
}

function Files({ env, table }: { env: Env; table: string }) {
  return (
    <span className="flex flex-wrap gap-x-3">
      <Link to="/file-tables/$table/keep" params={{ table }} search={{ env }}>
        Add a file
      </Link>
      <Link to="/file-tables/$table/checks" params={{ table }} search={{ env }}>
        Change its rules
      </Link>
      <Link to="/file-tables/$table" params={{ table }} search={{ env }}>
        What was read
      </Link>
    </span>
  )
}

function Seen({
  asset,
  parts,
  onAll,
}: {
  asset: ApiAssetDetail
  parts: TableParts
  onAll: () => void
}) {
  const access = parts.access.value
  if (!access) return parts.access.error ?? '…'
  const hidden = access.hidden_from_you
  const columns = hidden ? masksOf(hidden, asset.columns).length : 0
  return (
    <Button variant="link" onClick={onAll} className="whitespace-normal">
      {access.policies.length ? 'Some of it is hidden. ' : 'Everyone: '}
      {!columns && !hidden?.row_filter
        ? `${access.policies.length ? 'You see ' : ''}all columns`
        : columns
          ? `You see all but ${counted(columns, 'column')}`
          : 'You see some rows'}
    </Button>
  )
}

/** Where a table is kept, what builds it, and what loads it. */
function details(
  asset: ApiAssetDetail,
  loaded: boolean,
  env: Env,
  jobs: Array<string>,
): Array<NamedFact | null> {
  const named = jobs.filter((job) => !job.startsWith('__ASSET_JOB'))
  const { transform } = asset
  return [
    loaded && asset.relation
      ? [
          'Rows',
          <ExactRowCount key={`${env}:${asset.id}`} asset={asset} env={env} />,
        ]
      : null,
    asset.size_bytes == null ? null : ['Size', size(asset.size_bytes)],
    asset.relation
      ? [
          'In queries',
          <Mono key="relation" className="break-all">
            {inSql(asset.relation)}
          </Mono>,
        ]
      : null,
    asset.compute_kind
      ? ['Built with', asset.compute_kind.split(' · ')[0]]
      : null,
    transform?.path
      ? [
          'Written in',
          <IfPage key="path" name="models" otherwise={transform.path}>
            <Link
              to="/models"
              search={{ env, model: asset.id }}
              className="font-mono text-xs break-all"
            >
              {transform.path}
            </Link>
          </IfPage>,
        ]
      : null,
    named.length
      ? [
          'Loaded by',
          <span key="jobs" className="flex min-w-0 flex-col">
            {named.map((job) => (
              <Link
                key={job}
                to="/jobs/$jobName"
                params={{ jobName: job }}
                search={{ env }}
                className="truncate font-mono text-xs"
              >
                <JobName id={job} />
              </Link>
            ))}
          </span>,
        ]
      : null,
    asset.sort_order?.length
      ? ['Kept in order of', asset.sort_order.join(', ')]
      : null,
  ]
}

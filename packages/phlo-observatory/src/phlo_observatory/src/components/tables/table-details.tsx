/** A table or view's details: columns with comments, a data preview, its definition and size. */
import * as React from 'react'
import { CopyIcon, EyeIcon, Loader2Icon, TableIcon } from 'lucide-react'
import { WhatItIs } from '@/components/assets/said'
import { getCatalogDetails, getCatalogSample } from '@/lib/data/api/catalog'
import { ResultsGrid } from '@/components/query/result-views'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Segmented } from '@/components/ui/toggle-group'
import { Mono } from '@/components/phlo/status'
import { DataTable } from '@/components/ui/table'
import { Said } from '@/components/ui/notice'
import { FactGrid } from '@/components/ui/facts'
import type { PickTable } from '@/lib/pick-tables'
import type { CatalogDetails, CatalogSample } from '@/lib/data/api/catalog'

type Loaded<T> =
  | { state: 'loading' }
  | { state: 'ok'; data: T }
  | { state: 'unavailable'; message: string }

function useLoad<T>(
  load: () => Promise<
    { state: 'ok'; data: T } | { state: 'unavailable'; message: string }
  >,
  key: string,
  enabled: boolean,
): Loaded<T> {
  const [value, setValue] = React.useState<Loaded<T>>({ state: 'loading' })
  const loader = React.useRef(load)
  loader.current = load
  React.useEffect(() => {
    if (!enabled) return
    let live = true
    setValue({ state: 'loading' })
    loader.current().then(
      (result) => live && setValue(result),
      (error: unknown) =>
        live &&
        setValue({
          state: 'unavailable',
          message: error instanceof Error ? error.message : 'Could not load.',
        }),
    )
    return () => {
      live = false
    }
  }, [key, enabled])
  return value
}

const count = new Intl.NumberFormat()
const when = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

function Pending<T>({
  value,
  children,
}: {
  value: Loaded<T>
  children: (data: T) => React.ReactNode
}) {
  if (value.state === 'loading')
    return (
      <p className="flex items-center gap-2 px-4 py-6 text-[13px] text-muted-foreground">
        <Loader2Icon className="size-3.5 animate-spin" /> Loading
      </p>
    )
  if (value.state === 'unavailable')
    return (
      <Said tone="bad" className="px-4 py-6">
        {value.message}
      </Said>
    )
  return <>{children(value.data)}</>
}

function ColumnsTable({ details }: { details: CatalogDetails }) {
  return (
    <DataTable
      label="Columns"
      fills
      rows={details.columns}
      rowKey={(column) => column.name}
      columns={[
        {
          key: 'name',
          head: 'Column',
          kind: 'code',
          cell: (column) => column.name,
        },
        {
          key: 'type',
          head: 'Type',
          kind: 'code',
          cell: (column) => column.data_type ?? '–',
        },
        {
          key: 'comment',
          head: 'Comment',
          wrap: true,
          cell: (column) => column.comment ?? '',
        },
      ]}
    />
  )
}

function Facts({ details }: { details: CatalogDetails }) {
  const facts: Array<[string, React.ReactNode]> = [
    ['Kind', details.kind === 'view' ? 'View' : 'Table'],
    ['Columns', String(details.columns.length)],
  ]
  if (details.row_count !== null)
    facts.push(['Rows', count.format(details.row_count)])
  if (details.committed_at)
    facts.push(['Last change', when.format(new Date(details.committed_at))])
  if (details.snapshot_id)
    facts.push(['Snapshot', <Mono key="s">{details.snapshot_id}</Mono>])
  facts.push(['Data as of', <Mono key="r">{details.nessie_ref}</Mono>])
  return (
    <FactGrid
      className="grid-cols-2 px-4 py-3 @min-[40rem]/page:grid-cols-3"
      items={facts.map(([label, value]) => [label, value] as const)}
    />
  )
}

function Preview({ sample }: { sample: CatalogSample }) {
  return (
    <div className="flex max-h-[360px] flex-col">
      <ResultsGrid
        result={{
          columns: sample.columns.map((column) => ({
            name: column.name,
            type: column.type ?? null,
          })),
          rows: sample.rows,
          has_more: sample.has_more,
        }}
      />
      <p className="border-t border-line-soft px-4 py-2 text-xs text-muted-foreground">
        The first {sample.rows.length} rows
        {sample.has_more ? '. There are more.' : '.'}
      </p>
    </div>
  )
}

const asked = (env: string, table: PickTable | null) => ({
  key: table ? `${env}.${table.sql}` : '',
  about: { env, schema: table?.schema ?? '', table: table?.name ?? '' },
})

export function TableDetailsDialog({
  env,
  table,
  act,
  onClose,
}: {
  env: string
  table: PickTable | null
  act: { label: string; blocked?: string; run: (table: PickTable) => void }
  onClose: () => void
}) {
  const [tab, setTab] = React.useState<'columns' | 'preview' | 'ddl'>('columns')
  const { key, about } = asked(env, table)
  const details = useLoad(
    () => getCatalogDetails({ data: about }),
    key,
    table !== null,
  )
  const sample = useLoad(
    () => getCatalogSample({ data: about }),
    key,
    table !== null && tab === 'preview',
  )
  React.useEffect(() => setTab('columns'), [key])
  const Icon =
    details.state === 'ok' && details.data.kind === 'view' ? EyeIcon : TableIcon
  return (
    <Dialog open={table !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[760px]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Icon className="size-4 text-faint" />
            <span className="truncate font-mono text-[14px]">{table?.sql}</span>
          </DialogTitle>
          <DialogDescription>
            {details.state === 'ok' && details.data.comment ? (
              details.data.comment
            ) : table?.asset ? (
              <WhatItIs
                env={env}
                table={table.asset}
                text={table.description}
              />
            ) : (
              (table?.description ?? 'Nobody has described it yet.')
            )}
          </DialogDescription>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-0 p-0">
          <Pending value={details}>
            {(data) => <Facts details={data} />}
          </Pending>
          <div className="flex flex-wrap items-center gap-2 border-y border-line-soft px-4 py-2">
            <Segmented
              aria-label="Table details"
              value={tab}
              onValueChange={setTab}
              options={[
                { value: 'columns', label: 'Columns' },
                { value: 'preview', label: 'Data preview' },
                { value: 'ddl', label: 'Definition' },
              ]}
            />
            <span className="ml-auto" />
            <Button
              variant="ghost"
              size="sm"
              onClick={() =>
                void navigator.clipboard.writeText(table?.sql ?? '')
              }
            >
              <CopyIcon /> Copy name
            </Button>
            <Button
              size="sm"
              disabled={act.blocked !== undefined}
              title={act.blocked}
              onClick={() => {
                if (table) act.run(table)
                onClose()
              }}
            >
              {act.label}
            </Button>
          </div>
          <div className="max-h-[420px] min-h-[160px] overflow-auto">
            {tab === 'columns' ? (
              <Pending value={details}>
                {(data) => <ColumnsTable details={data} />}
              </Pending>
            ) : tab === 'preview' ? (
              <Pending value={sample}>
                {(data) => <Preview sample={data} />}
              </Pending>
            ) : (
              <Pending value={details}>
                {(data) => (
                  <pre className="m-0 px-4 py-3 font-mono text-[12px] leading-5 whitespace-pre-wrap text-text-2">
                    {data.ddl ??
                      'The query engine did not return a definition for this object.'}
                  </pre>
                )}
              </Pending>
            )}
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

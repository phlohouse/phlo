/** Lists a table's columns, what each holds, where it comes from, and how they have changed. */
import { Link } from '@tanstack/react-router'
import { EyeOffIcon } from 'lucide-react'
import { Heading } from '@/components/ui/heading'
import { isBookkeeping, schemaChanges, typeWords } from '@/lib/table-facts'
import { counted, tableName } from '@/lib/words'
import { HiddenNotice } from '@/components/assets/rows'
import { EmptyState } from '@/components/phlo/states'
import { DataTable } from '@/components/ui/table'
import { SidePanel } from '@/components/ui/side'
import type { Column as TableColumn } from '@/components/ui/table'
import type { HiddenColumns } from '@/lib/table-facts'
import type { ApiAssetDetail, AssetSchemaHistory } from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

type Column = ApiAssetDetail['columns'][number]

function Origins({
  origins,
  env,
}: {
  origins: Array<{ asset_key: Array<string>; column_name: string }>
  env: Env
}) {
  return origins.map(({ asset_key, column_name }) => {
    const table = asset_key.join('/')
    return (
      <Link
        key={`${table}.${column_name}`}
        to="/assets/$assetId"
        params={{ assetId: table }}
        search={{ env, tab: 'columns' }}
        title={`${table}.${column_name}`}
        className="block truncate font-mono text-xs"
      >
        {tableName(table)}.{column_name}
      </Link>
    )
  })
}

const columnTable = (
  asset: ApiAssetDetail,
  hidden: HiddenColumns | null,
  env: Env,
): Array<TableColumn<Column>> => [
  {
    key: 'name',
    head: 'Column',
    kind: 'code',
    heads: true,
    wrap: true,
    className: 'max-lg:flex-1',
    cell: (column) => (
      <>
        {column.name}
        {hidden?.masks.has(column.name.toLowerCase()) ? (
          <span className="mt-0.5 flex items-center gap-1.5 font-sans text-xs text-muted-foreground">
            <EyeOffIcon className="size-3.5" aria-hidden /> Hidden here
          </span>
        ) : null}
      </>
    ),
  },
  {
    key: 'type',
    head: 'What it holds',
    title: (column) => column.type ?? undefined,
    cell: (column) => (
      <>
        {typeWords(column.type)}
        {column.nullable === false ? (
          <span className="block text-xs text-muted-foreground">
            Always there
          </span>
        ) : null}
      </>
    ),
  },
  {
    key: 'about',
    head: 'What it is',
    phone: 'line',
    wrap: true,
    cell: (column) =>
      column.description ?? (
        <span className="text-muted-foreground">Nobody has said yet</span>
      ),
  },
  {
    key: 'from',
    head: 'Comes from',
    phone: 'line',
    cell: (column) => (
      <Origins origins={asset.column_lineage?.[column.name] ?? []} env={env} />
    ),
  },
]

export function ColumnsTab({
  asset,
  history,
  hidden,
  env,
}: {
  asset: ApiAssetDetail
  history: AssetSchemaHistory | null
  hidden: HiddenColumns | null
  env: Env
}) {
  const own = asset.columns.filter((column) => !isBookkeeping(column))
  const tools = asset.columns.filter(isBookkeeping)
  const changes = history ? schemaChanges(history.items) : []
  if (!asset.columns.length)
    return (
      <div className="px-3 py-3 lg:p-4">
        <EmptyState title="Its columns aren’t known yet">
          They show up here once the table has loaded.
        </EmptyState>
      </div>
    )
  return (
    <div className="grid min-h-0 grid-cols-1 @4xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="flex min-w-0 flex-col gap-4 px-3 py-3 lg:p-4">
        {hidden?.masks.size ? <HiddenNotice hidden={hidden} /> : null}
        <DataTable
          label="Columns"
          stacks
          columns={columnTable(asset, hidden, env)}
          rowKey={(column) => column.name}
          groups={[
            { key: 'own', rows: own },
            ...(tools.length
              ? [
                  {
                    key: 'tools',
                    title: `${counted(tools.length, 'column')} that phlo and its tools keep for themselves`,
                    rows: tools,
                  },
                ]
              : []),
          ]}
        />
      </div>
      <SidePanel from="pane">
        <Heading level={3} size="label">
          How they changed
        </Heading>
        {changes.length ? (
          <ol className="m-0 list-none p-0">
            {changes.map((change) => (
              <li
                key={change.id}
                className="border-b border-line-soft py-2.5 text-[13px] last:border-0"
              >
                {change.words.map((words) => (
                  <span key={words} className="block [overflow-wrap:anywhere]">
                    {words}
                  </span>
                ))}
              </li>
            ))}
          </ol>
        ) : (
          <p className="m-0 text-[13px] text-text-3">
            Earlier versions of the columns aren’t kept for this table.
          </p>
        )}
      </SidePanel>
    </div>
  )
}

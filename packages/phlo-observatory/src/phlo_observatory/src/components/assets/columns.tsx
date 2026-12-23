/** Lists a table's columns, what each holds, where it comes from, and how they have changed. */
import { Link } from '@tanstack/react-router'
import { EyeOffIcon } from 'lucide-react'
import { isBookkeeping, schemaChanges, typeWords } from '@/lib/table-facts'
import { counted, tableName } from '@/lib/words'
import { HiddenNotice } from '@/components/assets/rows'
import { Eyebrow } from '@/components/phlo/page'
import { EmptyState } from '@/components/phlo/states'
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

function ColumnRow({
  column,
  origins,
  mask,
  env,
}: {
  column: Column
  origins: Array<{ asset_key: Array<string>; column_name: string }>
  mask: boolean
  env: Env
}) {
  return (
    <tr className="align-top">
      <th
        scope="row"
        className="border-b border-line-soft py-2.5 pr-5 text-left font-mono text-[12.5px] font-normal [overflow-wrap:anywhere]"
      >
        {column.name}
        {mask ? (
          <span className="mt-0.5 flex items-center gap-1.5 font-sans text-xs text-muted-foreground">
            <EyeOffIcon className="size-3.5" aria-hidden /> Hidden here
          </span>
        ) : null}
      </th>
      <td
        className="border-b border-line-soft py-2.5 pr-5 whitespace-nowrap"
        title={column.type ?? undefined}
      >
        {typeWords(column.type)}
        {column.nullable === false ? (
          <span className="block text-xs text-muted-foreground">
            Always there
          </span>
        ) : null}
      </td>
      <td className="border-b border-line-soft py-2.5 pr-5 text-text-2 [overflow-wrap:anywhere]">
        {column.description ?? (
          <span className="text-muted-foreground">Nobody has said yet</span>
        )}
      </td>
      <td className="max-w-[240px] border-b border-line-soft py-2.5">
        <Origins origins={origins} env={env} />
      </td>
    </tr>
  )
}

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
      <div className="px-4 py-5 lg:px-8">
        <EmptyState title="Its columns aren’t known yet">
          They show up here once the table has loaded.
        </EmptyState>
      </div>
    )
  const row = (column: Column) => (
    <ColumnRow
      key={column.name}
      column={column}
      origins={asset.column_lineage?.[column.name] ?? []}
      mask={hidden?.masks.has(column.name.toLowerCase()) ?? false}
      env={env}
    />
  )
  return (
    <div className="grid min-h-0 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-4 px-4 py-6 lg:px-8">
        {hidden?.masks.size ? <HiddenNotice hidden={hidden} /> : null}
        <div
          tabIndex={0}
          role="region"
          aria-label="Columns. Scroll sideways to see all of it."
          className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <table
            aria-label="Columns"
            className="w-full min-w-[640px] border-collapse text-[13px]"
          >
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                {['Column', 'What it holds', 'What it is', 'Comes from'].map(
                  (heading) => (
                    <th
                      key={heading}
                      className="h-8 border-b border-line pr-5 font-normal"
                    >
                      {heading}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>{own.map(row)}</tbody>
            {tools.length ? (
              <tbody>
                <tr>
                  <th
                    colSpan={4}
                    scope="rowgroup"
                    className="pt-6 pb-1.5 text-left text-xs font-normal text-muted-foreground"
                  >
                    {counted(tools.length, 'column')} that phlo and its tools
                    keep for themselves
                  </th>
                </tr>
                {tools.map(row)}
              </tbody>
            ) : null}
          </table>
        </div>
      </div>
      <aside className="flex flex-col gap-2 border-t border-line px-4 py-6 lg:border-t-0 lg:border-l lg:px-[22px]">
        <Eyebrow>How they changed</Eyebrow>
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
      </aside>
    </div>
  )
}

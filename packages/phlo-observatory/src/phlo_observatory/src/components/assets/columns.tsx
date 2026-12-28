/** Lists a table's columns, what each holds, where it comes from, and how they have changed. */
import { Link } from '@tanstack/react-router'
import { EyeOffIcon } from 'lucide-react'
import {
  draftedColumnsSchema,
  saveDescriptions,
} from '@/lib/data/api/assistant'
import { useDraftedWords } from '@/lib/use-drafted-words'
import {
  DraftBar,
  SaveWords,
  Words,
  useSaveWords,
} from '@/components/ask/wording'
import { useAssistant } from '@/components/ask/assistant'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Heading } from '@/components/ui/heading'
import { isBookkeeping, schemaChanges, typeWords } from '@/lib/table-facts'
import { counted, tableName } from '@/lib/words'
import { HiddenNotice } from '@/components/assets/rows'
import { EmptyState } from '@/components/phlo/states'
import { DataTable } from '@/components/ui/table'
import { SidePanel } from '@/components/ui/side'
import type * as React from 'react'
import type { Column as TableColumn } from '@/components/ui/table'
import type { HiddenColumns } from '@/lib/table-facts'
import type { Ask } from '@/lib/data/api/assistant'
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
  words: (column: Column) => React.ReactNode,
): Array<TableColumn<Column>> => [
  {
    key: 'name',
    head: 'Column',
    kind: 'code',
    heads: true,
    wrap: true,
    className: '@max-two/page:flex-1',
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
    cell: words,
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

// No column is called this, so the table itself can be among them.
const theTable = ''

function draftsIn(result: Ask['result']) {
  const drafts = draftedColumnsSchema.safeParse(result)
  if (!drafts.success) return {}
  const { description, columns } = drafts.data
  return {
    ...(description?.text ? { [theTable]: description } : {}),
    ...Object.fromEntries(columns.map(({ name, ...draft }) => [name, draft])),
  }
}

/** What the table and its columns are, in words, with everything that changes them. */
function useDescriptions(asset: ApiAssetDetail, env: Env) {
  const canWrite =
    useActionPermission('v1_descriptions_save').allowed && !asset.exported
  const { ready } = useAssistant()
  const drafting = useDraftedWords({
    env,
    kind: 'descriptions',
    asset: asset.id,
    ready: ready && canWrite,
    read: draftsIn,
    open: (key) =>
      key === theTable
        ? !asset.description
        : asset.columns.some(
            ({ name, description }) => name === key && !description,
          ),
  })
  const { wording } = drafting
  const saving = useSaveWords(drafting, ({ [theTable]: table, ...columns }) =>
    saveDescriptions({
      data: { env, asset_id: asset.id, description: table, columns },
    }),
  )
  const own = asset.columns.filter((column) => !isBookkeeping(column))
  const missing = own.filter((column) => !column.description).length
  const shared = { wording, saving, canWrite }
  return {
    canWrite,
    column: (column: Column) => (
      <Words
        {...shared}
        id={column.name}
        name={column.name}
        now={column.description}
        canWrite={canWrite && !isBookkeeping(column)}
      />
    ),
    table: (
      <Words
        {...shared}
        id={theTable}
        name={`the table ${tableName(asset.id)}`}
        now={asset.description}
      />
    ),
    bar: canWrite ? (
      <DraftBar
        missing={
          missing
            ? `${missing} of ${counted(own.length, 'column')} ${missing === 1 ? 'has' : 'have'} no description`
            : asset.description
              ? null
              : 'The table has no description'
        }
        drafting={drafting}
        saving={saving}
        onDraft={() =>
          drafting.ask({
            kind: 'descriptions',
            asset_id: asset.id,
            table: !asset.description,
          })
        }
      />
    ) : null,
    save: <SaveWords wording={wording} saving={saving} />,
  }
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
  const words = useDescriptions(asset, env)
  const changes = history ? schemaChanges(history.items) : []
  if (!asset.columns.length)
    return (
      <div className="px-3 py-3 @two/page:p-4">
        <EmptyState title="Its columns aren’t known yet">
          They show up here once the table has loaded.
        </EmptyState>
      </div>
    )
  return (
    <>
      <div className="flex flex-col @4xl:flex-row">
        <div className="flex min-w-0 flex-col gap-4 px-3 py-3 @4xl:flex-1 @two/page:p-4">
          <section aria-label="What the table is" className="text-[13px]">
            <Heading level={3} size="small">
              What the table is
            </Heading>
            <div className="mt-0.5 max-w-[90ch]">{words.table}</div>
          </section>
          {words.bar}
          {hidden?.masks.size ? <HiddenNotice hidden={hidden} /> : null}
          <DataTable
            label="Columns"
            stacks
            columns={columnTable(asset, hidden, env, words.column)}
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
        <SidePanel name="columns" usual={300} from="pane">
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
                  {change.words.map((said) => (
                    <span key={said} className="block [overflow-wrap:anywhere]">
                      {said}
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
      {words.save}
    </>
  )
}

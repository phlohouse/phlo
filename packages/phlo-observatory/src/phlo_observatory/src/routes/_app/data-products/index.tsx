/** What the lakehouse offers to others: groups of tables, and tables that code declares. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { PlusIcon } from 'lucide-react'
import { z } from 'zod'
import { getDataProducts, groupState } from '@/lib/data/api/data-products'
import { NO_DOMAIN } from '@/lib/domains'
import { day, useTimeZone } from '@/lib/time'
import { counted, number, ownerName, tableName } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { NewProduct } from '@/components/data-products/new-product'
import {
  DeclaredView,
  productState,
  tableOf,
} from '@/components/data-products/declared'
import { ProductView } from '@/components/data-products/product'
import { ActionButton } from '@/components/phlo/action-button'
import { useDomains } from '@/components/phlo/domain'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { CheckLine } from '@/components/ui/checkbox'
import { Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { DataProduct, DeclaredProduct } from '@/lib/data/api/data-products'
import type { Column } from '@/components/ui/table'

export const Route = createFileRoute('/_app/data-products/')({
  validateSearch: z.object({
    archived: z.boolean().default(false),
    /** The product beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({
    env: search.env,
    include_archived: search.archived,
  }),
  loader: ({ deps }) => getDataProducts({ data: deps }),
  head: () => ({ meta: [{ title: 'Data products · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ProductsPage,
})

/** A line of the list: a group of tables made here, or one table that code declares. */
type Row = {
  id: string
  name: string
  domain: string
  state: string
  tables: Array<string>
  owner: string | null
  changed?: string
  words: Array<string>
  group?: DataProduct
  declared?: DeclaredProduct
}

const ofGroup = (group: DataProduct): Row => ({
  id: group.product_id,
  name: group.name,
  domain: group.domain ?? NO_DOMAIN,
  state: groupState(group),
  tables: group.member_table_ids,
  owner: group.owner,
  changed: group.updated_at,
  words: [group.purpose, ...group.classifications],
  group,
})

const ofDeclared = (declared: DeclaredProduct): Row => ({
  id: declared.product_id,
  name: tableName(declared.table_id),
  domain: declared.domain ?? NO_DOMAIN,
  state: productState(declared),
  tables: [declared.table_id],
  owner: declared.owner,
  words: declared.classifications,
  declared,
})

const wordsOf = ({ name, domain, owner, tables, words }: Row) =>
  [name, domain, owner ?? '', ...tables, ...words].join(' ').toLowerCase()

const columns = (
  zone: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<Row>> => [
  {
    key: 'name',
    head: 'Data product',
    title: ({ name }) => name,
    className: '@max-two/page:flex-1',
    cell: ({ id, name }) => (
      <RowButton
        onClick={() => onPick(id)}
        aria-current={id === picked ? 'true' : undefined}
        className="font-medium"
      >
        {name}
      </RowButton>
    ),
  },
  {
    key: 'state',
    head: 'State',
    width: '112px',
    className: 'text-muted-foreground',
    cell: ({ state }) => state,
  },
  {
    key: 'tables',
    head: 'Tables',
    width: '64px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: ({ tables }) => number(tables.length),
  },
  {
    key: 'owner',
    head: 'Owner',
    width: '24%',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: ({ owner }) => owner ?? undefined,
    cell: ({ owner }) => (owner ? ownerName(owner) : 'Nobody yet'),
  },
  {
    key: 'changed',
    head: 'Changed',
    width: '84px',
    className: 'text-muted-foreground',
    cell: ({ changed }) => (changed ? day(changed, zone) : 'In code'),
  },
]

function ProductsPage() {
  const { env, items, declared, tables } = Route.useLoaderData()
  const { archived, pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const zone = useTimeZone()
  const [creating, setCreating] = React.useState(false)
  const [query, setQuery] = React.useState('')
  const all = [...items.map(ofGroup), ...declared.items.map(ofDeclared)]
  const { rows, groups } = useDomains(
    all.filter((row) => wordsOf(row).includes(query.toLowerCase())),
    ({ domain }) => domain,
    { noun: 'product' },
  )
  const set = (next: { archived?: boolean; pick?: string }, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace,
      resetScroll: false,
    })
  const open = (id: string) => {
    setCreating(false)
    set({ pick: id }, pick !== undefined)
  }
  const picking = usePicked(rows, ({ id }) => id, pick, open)
  return (
    <>
      <PageHeader
        title="Data products"
        meta={counted(all.length, 'product')}
        actions={
          <ActionButton
            operation="v1_data_product_create"
            onClick={() => setCreating(true)}
          >
            <PlusIcon />
            New data product
          </ActionButton>
        }
      />
      <Split
        name="data-products"
        side="detail"
        picked={creating || (pick !== undefined && picking.row !== undefined)}
        list={
          <>
            <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-3 py-1.5">
              <SearchBox
                value={query}
                placeholder="Find a product, table or owner"
                onChange={(words) => {
                  setQuery(words)
                  set({ pick: undefined })
                }}
                className="w-full min-w-40 @min-[40rem]/page:flex-1"
              />
              <CheckLine
                checked={archived}
                onCheckedChange={(on) => set({ archived: on, pick: undefined })}
              >
                Show archived ones too
              </CheckLine>
            </div>
            <DataTable
              label="Data products"
              frameless
              stacks
              groups={groups}
              rowKey={({ id }) => id}
              isSelected={({ id }) => !creating && id === picking.id}
              columns={columns(zone, picking.id, open)}
              empty={
                all.length
                  ? 'No data product matches.'
                  : 'There are no data products yet. A data product names the tables that belong together, who looks after them and what they are for.'
              }
            />
          </>
        }
        detail={
          creating ? (
            <NewProduct
              env={env}
              tables={tables}
              onCancel={() => setCreating(false)}
              onCreated={(product) => {
                void router.invalidate()
                open(product.product_id)
              }}
            />
          ) : picking.row?.declared ? (
            <DeclaredView
              key={picking.row.id}
              env={env}
              product={picking.row.declared}
              table={tableOf(picking.row.declared, tables)}
              onChanged={() => void router.invalidate()}
              previous={picking.previous}
              next={picking.next}
              onBack={() => set({ pick: undefined })}
            />
          ) : picking.row?.group ? (
            <ProductView
              key={picking.row.id}
              product={picking.row.group}
              tables={tables}
              previous={picking.previous}
              next={picking.next}
              onBack={() => set({ pick: undefined })}
              onChanged={() => void router.invalidate()}
              onDeleted={() => {
                set({ pick: undefined })
                void router.invalidate()
              }}
            />
          ) : undefined
        }
      />
    </>
  )
}

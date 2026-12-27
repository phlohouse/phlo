/** Sets of tables that belong together, each with an owner and what it is for. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { PlusIcon } from 'lucide-react'
import { z } from 'zod'
import { getDataProducts } from '@/lib/data/api/data-products'
import { day, useTimeZone } from '@/lib/time'
import { counted, number } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { NewProduct } from '@/components/data-products/new-product'
import { ProductView } from '@/components/data-products/product'
import { ActionButton } from '@/components/phlo/action-button'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { CheckLine } from '@/components/ui/checkbox'
import { Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { DataProduct } from '@/lib/data/api/data-products'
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

const wordsOf = (item: DataProduct) =>
  [
    item.name,
    item.purpose,
    item.owner,
    ...item.classifications,
    ...item.member_dataset_ids,
  ]
    .join(' ')
    .toLowerCase()

const columns = (
  zone: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<DataProduct>> => [
  {
    key: 'name',
    head: 'Data product',
    title: ({ name }) => name,
    className: '@max-two/page:flex-1',
    cell: (item) => (
      <RowButton
        onClick={() => onPick(item.product_id)}
        aria-current={item.product_id === picked ? 'true' : undefined}
        className="font-medium"
      >
        {item.name}
      </RowButton>
    ),
  },
  {
    key: 'state',
    head: 'State',
    width: '84px',
    className: 'text-muted-foreground',
    cell: ({ status }) => (status === 'archived' ? 'Archived' : 'Draft'),
  },
  {
    key: 'tables',
    head: 'Tables',
    width: '64px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: ({ member_dataset_ids: ids }) => number(ids.length),
  },
  {
    key: 'owner',
    head: 'Owner',
    width: '24%',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: ({ owner }) => owner,
    cell: ({ owner }) => owner,
  },
  {
    key: 'changed',
    head: 'Changed',
    width: '84px',
    className: 'text-muted-foreground',
    cell: ({ updated_at }) => day(updated_at, zone),
  },
]

function ProductsPage() {
  const { env, items, tables } = Route.useLoaderData()
  const { archived, pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const zone = useTimeZone()
  const [creating, setCreating] = React.useState(false)
  const [query, setQuery] = React.useState('')
  const shown = items.filter((item) =>
    wordsOf(item).includes(query.toLowerCase()),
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
  const picking = usePicked(shown, (item) => item.product_id, pick, open)
  return (
    <>
      <PageHeader
        title="Data products"
        meta={counted(items.length, 'product')}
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
              rows={shown}
              rowKey={(item) => item.product_id}
              isSelected={(item) => !creating && item.product_id === picking.id}
              columns={columns(zone, picking.id, open)}
              empty={
                items.length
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
          ) : picking.row ? (
            <ProductView
              key={picking.row.product_id}
              product={picking.row}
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

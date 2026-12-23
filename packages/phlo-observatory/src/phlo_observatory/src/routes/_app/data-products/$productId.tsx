/** One data product on a page of its own. */
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { getDataProduct } from '@/lib/data/api/data-products'
import { ProductView } from '@/components/data-products/product'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/data-products/$productId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps, params }) =>
    getDataProduct({ data: { env: deps.env, product_id: params.productId } }),
  head: () => ({ meta: [{ title: 'Data product · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ProductPage,
})

function ProductPage() {
  const { product, tables } = Route.useLoaderData()
  const router = useRouter()
  const navigate = Route.useNavigate()
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Data products', to: '/data-products' }]}
        title={product.name}
      />
      <Pane>
        <ProductView
          product={product}
          tables={tables}
          alone
          onChanged={() => void router.invalidate()}
          onDeleted={() =>
            void navigate({
              to: '/data-products',
              search: { env: product.env },
            })
          }
        />
      </Pane>
    </>
  )
}

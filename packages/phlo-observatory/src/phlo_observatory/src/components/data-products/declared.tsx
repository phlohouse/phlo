/** A data product that the project's code declares: one table with a promise and an owner. */
import { Link } from '@tanstack/react-router'
import { TableOwner } from '@/components/assets/table-owner'
import { productQuery } from '@/lib/data/api/data-products'
import { counted, ownerName, sentence } from '@/lib/words'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import { PublishButton } from './publish'
import type { Steps } from '@/components/activity/cause'
import type { DeclaredProduct } from '@/lib/data/api/data-products'
import type { ListedTable } from '@/lib/data/api/tables'

/** How far a table has come on its way to the people who use it. */
export const productState = ({
  publication_state: published,
  review_state: reviewed,
}: DeclaredProduct) => sentence(published ?? reviewed ?? 'not published')

/** The code can name a table by its asset, as in ``dlt_orders``, or by its place. */
export const tableOf = (
  { asset_id: asset, table_id: id }: DeclaredProduct,
  tables: Array<ListedTable>,
) =>
  tables.find((table) => table.asset_id === (asset ?? id)) ??
  tables.find((table) => table.relation === id)

export function DeclaredView({
  env,
  product,
  table,
  onChanged,
  ...steps
}: Steps & {
  env: string
  product: DeclaredProduct
  table?: ListedTable
  onChanged: () => void
}) {
  const { table_id: id, asset_id: asset, owner, readiness } = product
  const quiet = buttonVariants({ variant: 'outline' })
  return (
    <>
      <PickHeader
        title={id}
        {...steps}
        actions={
          <>
            {product.publication_state === null ||
            product.publication_state === 'draft' ? (
              <PublishButton
                env={env}
                id={id}
                name={id}
                declared
                onChanged={onChanged}
              />
            ) : null}
            {table ? (
              <Link
                to="/assets/$assetId"
                params={{ assetId: table.asset_id }}
                search={{ env }}
                className={quiet}
              >
                Open the table
              </Link>
            ) : null}
            <IfPage name="query">
              <Link
                to="/query"
                search={{ env, sql: productQuery(table?.relation ?? id) }}
                className={quiet}
              >
                Query it
              </Link>
            </IfPage>
          </>
        }
      >
        {table?.description ??
          'The project’s code says what this table promises and who looks after it.'}
      </PickHeader>
      <FactStrip
        items={[
          ['State', productState(product)],
          ['Approval', sentence(product.approval_state ?? 'not asked for')],
          [
            'Owner',
            asset ? (
              <TableOwner key="owner" env={env} table={asset} owner={owner} />
            ) : owner ? (
              ownerName(owner)
            ) : (
              'Nobody yet'
            ),
          ],
          ['Data class', product.classifications.join(', ') || 'Not said'],
        ]}
      />
      <Block
        title={
          readiness.ready
            ? `Ready to ${readiness.action}`
            : `Not ready to ${readiness.action}`
        }
        aside={
          readiness.reasons.length
            ? counted(readiness.reasons.length, 'reason')
            : undefined
        }
      >
        {readiness.reasons.length ? (
          <ul className="m-0 list-disc space-y-0.5 pl-4 text-[13px]">
            {readiness.reasons.map((why) => (
              <li key={why}>{sentence(why)}</li>
            ))}
          </ul>
        ) : (
          <Said>Nothing stands in the way.</Said>
        )}
      </Block>
      <Said className="px-3 py-2">
        This is the same in every environment. Loading the table does not
        publish it.
      </Said>
    </>
  )
}

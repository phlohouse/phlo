/** One data product: what it is for, and the tables that belong to it. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { WhatItIs } from '@/components/assets/said'
import {
  groupState,
  productQuery,
  publishedTables,
} from '@/lib/data/api/data-products'
import { day, useTimeZone } from '@/lib/time'
import { counted, number, sentence, tableName } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { DraftLifecycleActions } from '@/components/phlo/draft-lifecycle'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Block, ListPad, PickHeader } from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import { NewProduct } from './new-product'
import { PublishButton } from './publish'
import type { Steps } from '@/components/activity/cause'
import type { MarkTone } from '@/components/ui/marks'
import type { DataProduct } from '@/lib/data/api/data-products'
import type { ListedTable } from '@/lib/data/api/tables'

const standing: Record<ListedTable['state'], { says: string; tone: MarkTone }> =
  {
    up_to_date: { says: 'Up to date', tone: 'ok' },
    late: { says: 'Behind', tone: 'warn' },
    stopped: { says: 'Failed', tone: 'bad' },
    never_loaded: { says: 'Never loaded', tone: 'none' },
    off: { says: 'Turned off', tone: 'none' },
  }

export function ProductView({
  product,
  tables,
  alone = false,
  onChanged,
  onDeleted,
  ...steps
}: Steps & {
  product: DataProduct
  tables: Array<ListedTable>
  alone?: boolean
  onChanged: () => void
  onDeleted: () => void
}) {
  const [editing, setEditing] = React.useState(false)
  const zone = useTimeZone()
  const { env, members, product_id: id, version, status } = product
  const archived = status === 'archived'
  const quiet = buttonVariants({ variant: 'outline' })
  const ready = members.filter(
    ({ canonical }) => canonical?.readiness.ready,
  ).length
  if (editing && !archived)
    return (
      <NewProduct
        key={version}
        env={env}
        product={product}
        tables={tables}
        onCancel={() => setEditing(false)}
        onCreated={() => {
          setEditing(false)
          onChanged()
        }}
      />
    )
  return (
    <>
      <PickHeader
        title={product.name}
        {...steps}
        actions={
          <>
            {alone ? null : (
              <Link
                to="/data-products/$productId"
                params={{ productId: id }}
                search={{ env }}
                className={quiet}
              >
                Open
              </Link>
            )}
            {members.length ? (
              <IfPage name="query">
                <Link
                  to="/query"
                  search={{ env, sql: productQuery(members[0].table_id) }}
                  className={quiet}
                >
                  Query it
                </Link>
              </IfPage>
            ) : null}
            {archived || groupState(product) === 'Published' ? null : (
              <PublishButton
                env={env}
                id={id}
                name={product.name}
                version={version}
                onChanged={onChanged}
              />
            )}
            {archived ? null : (
              <ActionButton
                operation="v1_data_product_update"
                variant="outline"
                onClick={() => setEditing(true)}
              >
                Change it
              </ActionButton>
            )}
          </>
        }
      >
        {product.purpose}
      </PickHeader>
      <FactStrip
        items={[
          ['State', groupState(product)],
          ['Tables', number(members.length)],
          ['Ready to publish', `${number(ready)} of ${number(members.length)}`],
          [
            'Published',
            `${number(publishedTables(product))} of ${number(members.length)}`,
          ],
          ['Owner', product.owner],
        ]}
      />
      <Block title="Its tables" aside={counted(members.length, 'table')} flush>
        <ul aria-label="Its tables" className="m-0 list-none p-0">
          {members.map((member) => (
            <Member
              key={member.table_id}
              member={member}
              env={env}
              table={tables.find(
                ({ relation }) => relation === member.table_id,
              )}
            />
          ))}
        </ul>
      </Block>
      {groupState(product) === 'Draft' ? (
        <Said className="px-3 py-2">
          It is published once each of its tables is. <b>Publish</b> does them
          all at once, when none of them lacks something.
        </Said>
      ) : null}
      <Block title="About it">
        <Facts
          keyWidth={96}
          items={[
            ['Data class', product.classifications.join(', ')],
            ['Version', `${version}, from ${day(product.updated_at, zone)}`],
            ['Made', day(product.created_at, zone)],
            ['Sharing', product.sharing_reason],
          ]}
        />
      </Block>
      <ListPad className="flex flex-wrap items-center gap-1.5">
        <DraftLifecycleActions
          key={`${id}:${version}`}
          kind="product"
          env={env}
          id={id}
          version={version}
          status={status}
          onChanged={onChanged}
          onReclaimed={onDeleted}
        />
      </ListPad>
    </>
  )
}

function Member({
  member,
  table,
  env,
}: {
  member: DataProduct['members'][number]
  table: ListedTable | undefined
  env: string
}) {
  const { table_id: id, canonical, reason } = member
  const state = table ? standing[table.state] : null
  const held = canonical?.readiness.reasons ?? []
  return (
    <li className="flex flex-col gap-0.5 border-t border-line-soft px-3 py-1.5 text-[13px]">
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={state?.tone ?? 'none'} />
        {table ? (
          <Link
            to="/assets/$assetId"
            params={{ assetId: table.asset_id }}
            search={{ env }}
            title={id}
            className="min-w-0 truncate font-mono text-[12.5px]"
          >
            {tableName(id)}
          </Link>
        ) : (
          <code className="min-w-0 truncate text-[12.5px]">{id}</code>
        )}
        <span className="ml-auto shrink-0 text-muted-foreground">
          {state?.says ?? 'Not a table here'}
        </span>
      </span>
      <span className="pl-4 text-[12.5px] text-muted-foreground">
        {table ? (
          <WhatItIs env={env} table={table.asset_id} text={table.description} />
        ) : (
          'It is not in the lakehouse now, so nobody can say here what it is.'
        )}
      </span>
      {reason ? (
        <Said tone="warn" className="pl-4">
          {reason}
        </Said>
      ) : null}
      {held.length ? (
        <Fold
          title={`Not ready to publish, for ${counted(held.length, 'reason')}`}
          className="pl-4"
        >
          <ul className="m-0 list-disc space-y-0.5 pl-4">
            {held.map((why) => (
              <li key={why}>{sentence(why)}</li>
            ))}
          </ul>
        </Fold>
      ) : null}
    </li>
  )
}

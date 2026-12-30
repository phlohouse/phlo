/** One table: whether it can be trusted, what is in it, where it comes from and who sees it. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { assetTabSchema, getAssetDetail, tabOf } from '@/lib/data/api/assets'
import { useRefresh } from '@/lib/use-refresh'
import { tableName } from '@/lib/words'
import {
  TableActions,
  TableBody,
  TableDialogs,
  TableTabs,
} from '@/components/assets/view'
import { AskedFor, ReportsAbout } from '@/components/problems/reports-about'
import { DroppedHere } from '@/components/tables/dropped'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { KindMark, Mono } from '@/components/phlo/status'
import { Tabs, TabsContent } from '@/components/ui/tabs'
import type { Asked } from '@/components/problems/dialogs'

const searchSchema = z.object({
  tab: assetTabSchema.default('overview').catch('overview'),
  dialog: z
    .enum(['materialize', 'backfill', 'audit', 'off', 'report'])
    .optional()
    .catch(undefined),
  /** The column that is open beside the others. */
  column: z.string().optional().catch(undefined),
})

export const Route = createFileRoute('/_app/assets/$assetId')({
  validateSearch: searchSchema,
  loaderDeps: ({ search }) => ({ env: search.env, tab: search.tab }),
  loader: ({ params: { assetId: id }, deps: { env, tab } }) =>
    getAssetDetail({ data: { id, env, tab } }),
  staleTime: 10_000,
  head: ({ params }) => ({
    meta: [{ title: `${tableName(params.assetId)} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such table"
      action={<Link to="/assets">See all tables</Link>}
    >
      It was removed from the project, or it has another name now.
    </Missing>
  ),
  component: TablePage,
})

function TablePage() {
  const page = Route.useLoaderData()
  const { asset } = page
  const { tab: chosen, dialog, column } = Route.useSearch()
  const [asked, setAsked] = React.useState<Asked>()
  const kind = asset.exported ? 'file' : 'table'
  const tab = tabOf(kind, chosen)
  const navigate = Route.useNavigate()
  useRefresh(60)
  const set = (next: Partial<z.infer<typeof searchSchema>>) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace: true,
    })
  return (
    <>
      <PageHeader
        crumbs={[
          asset.exported
            ? {
                label: 'Exported files',
                to: '/assets',
                search: { kind: 'file' },
              }
            : { label: 'Tables', to: '/assets' },
        ]}
        title={
          <span className="flex items-center gap-2" title={asset.id}>
            <KindMark kind={kind} layer={asset.layer ?? null} />
            <Mono className="text-[13px]">{tableName(asset.id)}</Mono>
          </span>
        }
        actions={
          <TableActions
            page={page}
            onDialog={(next) => set({ dialog: next })}
          />
        }
      />
      {page.dropped ? (
        <DroppedHere env={page.env} dropped={page.dropped} />
      ) : (
        <Tabs
          className="flex-1"
          value={tab}
          onValueChange={(value) =>
            set({ tab: assetTabSchema.parse(value), column: undefined })
          }
        >
          <TableTabs tab={tab} kind={kind} />
          <AskedFor asked={asked} table={asset.id} />
          <ReportsAbout env={page.env} table={asset.id} />
          <TabsContent
            value={tab}
            className="@container flex flex-col overflow-y-auto"
          >
            <TableBody
              page={page}
              column={column}
              onColumn={(name) => set({ column: name })}
              onTab={(next) => set({ tab: next })}
              onDialog={(next) => set({ dialog: next })}
            />
          </TabsContent>
        </Tabs>
      )}
      <TableDialogs
        page={page}
        dialog={dialog}
        onAsked={setAsked}
        onClose={() => set({ dialog: undefined })}
      />
    </>
  )
}

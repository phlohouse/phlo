/** One table: whether it can be trusted, what is in it, where it comes from and who sees it. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import {
  CodeIcon,
  EllipsisIcon,
  HistoryIcon,
  NetworkIcon,
  PencilIcon,
  PlusIcon,
  RotateCwIcon,
} from 'lucide-react'
import { z } from 'zod'
import { Heading } from '@/components/ui/heading'
import {
  assetTabSchema,
  getAssetChecks,
  getAssetDetail,
  getAssetPreview,
  getTableAccess,
} from '@/lib/data/api/assets'
import { getFileTables } from '@/lib/data/api/file-tables'
import { getTableMap } from '@/lib/data/api/tables'
import { hiddenHere, inSql } from '@/lib/table-facts'
import { useRefresh } from '@/lib/use-refresh'
import { tableName } from '@/lib/words'
import { AccessTab } from '@/components/assets/access'
import { AddAuditDialog } from '@/components/assets/add-audit-dialog'
import { BackfillDialog } from '@/components/assets/backfill-dialog'
import { ChecksTab } from '@/components/assets/checks'
import { ColumnsTab } from '@/components/assets/columns'
import { HistoryTab } from '@/components/assets/history'
import { MaterializeDialog } from '@/components/assets/materialize-dialog'
import { OverviewTab, later } from '@/components/assets/overview'
import { DataTab } from '@/components/assets/rows'
import { WhereFromTab } from '@/components/assets/where-from'
import { ExtensionSlots } from '@/components/phlo/extension-slots'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { LayerSwatch, Mono } from '@/components/phlo/status'
import { ListButton } from '@/components/tables/lists'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

const sampleSize = 10

export const Route = createFileRoute('/_app/assets/$assetId')({
  validateSearch: z.object({
    tab: assetTabSchema.default('overview').catch('overview'),
    dialog: z.enum(['materialize', 'backfill', 'audit']).optional(),
  }),
  loaderDeps: ({ search }) => ({ env: search.env, tab: search.tab }),
  loader: async ({ params: { assetId: id }, deps: { env, tab } }) => {
    const page = await getAssetDetail({ data: { id, env, tab } })
    if (tab !== 'overview') return { ...page, extras: null }
    const { relation } = page.asset
    return {
      ...page,
      // The page is there while these are still being read.
      extras: {
        rows: relation
          ? later(getAssetPreview({ data: { id, env, limit: sampleSize } }))
          : null,
        checks: later(getAssetChecks({ data: { id, env } })),
        // Only a table made from files has these.
        files: later(
          getFileTables({ data: { env } }).then(
            ({ items }) =>
              items.find((item) => item.asset_id === id)?.table ?? null,
          ),
        ),
        map: later(getTableMap({ data: { env, table: id, back: 3 } })),
        access: relation
          ? later(getTableAccess({ data: { env, relation } }))
          : null,
      },
    }
  },
  head: ({ params }) => ({
    meta: [{ title: `${tableName(params.assetId)} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  component: TablePage,
})

const labels = {
  overview: 'Overview',
  data: 'Data',
  columns: 'Columns',
  lineage: 'Where it comes from',
  history: 'History',
  checks: 'Checks',
  access: 'Who can see it',
} satisfies Record<z.infer<typeof assetTabSchema>, string>

function TablePage() {
  const page = Route.useLoaderData()
  const { asset, jobs, env } = page
  const { tab, dialog } = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const tabs = React.useRef<HTMLDivElement>(null)
  useRefresh(60)
  React.useEffect(() => {
    tabs.current
      ?.querySelector('[data-active]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [tab])
  const open = (next: typeof dialog) =>
    void navigate({
      search: (previous) => ({ ...previous, dialog: next }),
      replace: true,
    })
  const loads = !asset.is_source && jobs.length > 0
  const canCheck = asset.columns.length > 0
  const jobIds = jobs.map((job) => job.id)
  const close = () => open(undefined)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Tables', to: '/assets' }]}
        title={
          <Mono className="text-[13px]" title={asset.id}>
            {tableName(asset.id)}
          </Mono>
        }
        actions={
          <>
            <ExtensionSlots
              slotId="asset.detail.actions"
              props={{ asset, env }}
            />
            <DropdownMenu>
              <DropdownMenuTrigger
                aria-label="More to do with this table"
                className={buttonVariants({ variant: 'outline' })}
              >
                <EllipsisIcon />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem
                  disabled={!loads || !asset.load_modes.includes('backfill')}
                  onClick={() => open('backfill')}
                >
                  <HistoryIcon className="size-4" /> Load older days
                </DropdownMenuItem>
                <DropdownMenuItem
                  disabled={!canCheck}
                  onClick={() => open('audit')}
                >
                  <PlusIcon className="size-4" /> Add a check
                </DropdownMenuItem>
                {asset.transform ? (
                  <DropdownMenuItem
                    onClick={() =>
                      void navigate({
                        to: '/models',
                        search: { env, model: asset.transform?.model },
                      })
                    }
                  >
                    <PencilIcon className="size-4" /> Change its SQL
                  </DropdownMenuItem>
                ) : null}
                <DropdownMenuItem
                  onClick={() =>
                    void navigate({
                      to: '/map',
                      search: { env, table: asset.id },
                    })
                  }
                >
                  <NetworkIcon className="size-4" /> See it on the map
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <ListButton env={env} asset={asset.id} />
            <Button
              variant="outline"
              disabled={!loads}
              title={loads ? undefined : 'No job loads this table.'}
              onClick={() => open('materialize')}
            >
              <RotateCwIcon /> Update now
            </Button>
            <Link
              to="/query"
              search={{
                env,
                sql: asset.relation
                  ? `select *\nfrom ${inSql(asset.relation)}\nlimit 100`
                  : undefined,
              }}
              className={buttonVariants()}
            >
              <CodeIcon /> Ask a question
            </Link>
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <Tabs
          className="min-h-full"
          value={tab}
          onValueChange={(value) =>
            void navigate({
              search: (previous) => ({
                ...previous,
                tab: assetTabSchema.parse(value),
              }),
              replace: true,
            })
          }
        >
          <div className="flex flex-col gap-1.5 border-b border-line px-4 pt-5 lg:px-8 lg:pt-6">
            <Heading
              level={2}
              size="page"
              code
              className="flex items-center gap-2.5"
            >
              {asset.layer ? (
                <LayerSwatch layer={asset.layer} size="lg" />
              ) : null}
              {tableName(asset.id)}
            </Heading>
            <p className="m-0 max-w-[90ch] text-[13px] leading-normal text-text-2">
              {asset.description ?? 'Nobody has said what this is yet.'}
            </p>
            <TabsList
              ref={tabs}
              aria-label="Parts of this page"
              className="-mx-4 overflow-x-auto border-b-0 px-4 pt-3 pb-3 [scrollbar-width:none] lg:-mx-3 lg:px-0"
            >
              {assetTabSchema.options.map((value) => (
                <TabsTrigger
                  key={value}
                  value={value}
                  className="shrink-0 whitespace-nowrap"
                >
                  {labels[value]}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
          <TabsContent value={tab} className="flex flex-col *:flex-1">
            <TabBody
              page={page}
              jobs={jobIds}
              onAddCheck={canCheck ? () => open('audit') : null}
              onChanged={() => void router.invalidate()}
            />
          </TabsContent>
        </Tabs>
      </div>
      <MaterializeDialog
        key={`${env}:${asset.id}`}
        open={dialog === 'materialize'}
        onClose={close}
        assetId={asset.id}
        env={env}
        jobs={jobIds}
        modes={asset.load_modes}
      />
      <BackfillDialog
        key={`backfill:${env}:${asset.id}`}
        open={dialog === 'backfill'}
        onClose={close}
        assetId={asset.id}
        env={env}
        jobs={jobIds}
      />
      <AddAuditDialog
        key={`audit:${env}:${asset.id}`}
        open={dialog === 'audit'}
        onClose={close}
        assetId={asset.id}
        env={env}
        columns={asset.columns}
      />
    </>
  )
}

function TabBody({
  page,
  jobs,
  onAddCheck,
  onChanged,
}: {
  page: ReturnType<typeof Route.useLoaderData>
  jobs: Array<string>
  onAddCheck: (() => void) | null
  onChanged: () => void
}) {
  const { asset, env } = page
  switch (page.kind) {
    case 'overview':
      return page.extras ? (
        <OverviewTab
          key={asset.id}
          asset={asset}
          about={page.about}
          extras={page.extras}
          env={env}
          jobs={jobs}
          onAddCheck={onAddCheck}
        />
      ) : null
    case 'data':
      return (
        <DataTab
          key={asset.id}
          asset={asset}
          first={page.data}
          hidden={hiddenHere(page.access)}
        />
      )
    case 'columns':
      return (
        <ColumnsTab
          asset={asset}
          history={page.history}
          hidden={hiddenHere(page.access)}
          env={env}
        />
      )
    case 'lineage':
      return <WhereFromTab asset={asset} map={page.map} env={env} />
    case 'history':
      return (
        <HistoryTab
          about={page.about}
          versions={page.versions}
          env={env}
          onChanged={onChanged}
        />
      )
    case 'checks':
      return (
        <ChecksTab
          checks={page.checks}
          env={env}
          addCheck={
            <Button
              variant="outline"
              disabled={!onAddCheck}
              onClick={() => onAddCheck?.()}
            >
              <PlusIcon /> Add a check
            </Button>
          }
        />
      )
    case 'access':
      return (
        <AccessTab
          asset={asset}
          data={page.access}
          opened={page.opened}
          queries={page.queries}
        />
      )
    case 'unavailable':
      return (
        <div className="px-4 py-5 lg:px-8">
          <EmptyState
            title="This part could not be read"
            action={
              <Button variant="outline" onClick={onChanged}>
                Try again
              </Button>
            }
          >
            {page.message}
          </EmptyState>
        </div>
      )
  }
}

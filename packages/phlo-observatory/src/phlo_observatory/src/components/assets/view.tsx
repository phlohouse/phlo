/** Everything that can be opened about a table and done to it, on its page and beside the list. */
import * as React from 'react'
import { Link, useNavigate, useRouter } from '@tanstack/react-router'
import {
  CodeIcon,
  EllipsisIcon,
  HistoryIcon,
  NetworkIcon,
  PencilIcon,
  PlusIcon,
  RotateCwIcon,
} from 'lucide-react'
import { assetTabSchema } from '@/lib/data/api/assets'
import { hiddenHere, inSql } from '@/lib/table-facts'
import { AccessTab } from '@/components/assets/access'
import { AddAuditDialog } from '@/components/assets/add-audit-dialog'
import { BackfillDialog } from '@/components/assets/backfill-dialog'
import { ChecksTab } from '@/components/assets/checks'
import { ColumnsTab } from '@/components/assets/columns'
import { HistoryTab } from '@/components/assets/history'
import { MaterializeDialog } from '@/components/assets/materialize-dialog'
import { OverviewPage, OverviewPane } from '@/components/assets/overview'
import { useTableParts } from '@/components/assets/parts'
import { DataTab } from '@/components/assets/rows'
import { WhereFromTab } from '@/components/assets/where-from'
import { ExtensionSlots } from '@/components/phlo/extension-slots'
import { EmptyState } from '@/components/phlo/states'
import { ListButton } from '@/components/tables/lists'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { getAssetDetail } from '@/lib/data/api/assets'
import type { z } from 'zod'

export type TableView = Awaited<ReturnType<typeof getAssetDetail>>
export type TableTab = z.infer<typeof assetTabSchema>
export type TableDialog = 'materialize' | 'backfill' | 'audit'

const labels = {
  overview: 'Overview',
  data: 'Data',
  columns: 'Columns',
  lineage: 'Where it comes from',
  history: 'History',
  checks: 'Checks',
  access: 'Who can see it',
} satisfies Record<TableTab, string>

export function TableTabs({ tab }: { tab: TableTab }) {
  const tabs = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    tabs.current
      ?.querySelector('[data-active]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [tab])
  return (
    <TabsList ref={tabs} aria-label="Parts of this table">
      {assetTabSchema.options.map((value) => (
        <TabsTrigger key={value} value={value}>
          {labels[value]}
        </TabsTrigger>
      ))}
    </TabsList>
  )
}

const canCheck = ({ asset }: TableView) => asset.columns.length > 0
const canLoad = ({ asset, jobs }: TableView) =>
  !asset.is_source && jobs.length > 0

/** The buttons of a table. Beside the list they take less room. */
export function TableActions({
  page,
  compact = false,
  onDialog: open,
}: {
  page: TableView
  compact?: boolean
  onDialog: (dialog: TableDialog) => void
}) {
  const { asset, env } = page
  const navigate = useNavigate()
  const loads = canLoad(page)
  return (
    <>
      <ExtensionSlots slotId="asset.detail.actions" props={{ asset, env }} />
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
            disabled={!canCheck(page)}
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
              void navigate({ to: '/map', search: { env, table: asset.id } })
            }
          >
            <NetworkIcon className="size-4" /> See it on the map
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ListButton env={env} asset={asset.id} compact={compact} />
      {compact ? (
        <Link
          to="/assets/$assetId"
          params={{ assetId: asset.id }}
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          Open
        </Link>
      ) : null}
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
  )
}

export function TableDialogs({
  page: { asset, jobs, env },
  dialog,
  onClose,
}: {
  page: TableView
  dialog: TableDialog | undefined
  onClose: () => void
}) {
  const jobIds = jobs.map((job) => job.id)
  const shared = { onClose, assetId: asset.id, env }
  return (
    <>
      <MaterializeDialog
        key={`${env}:${asset.id}`}
        {...shared}
        open={dialog === 'materialize'}
        jobs={jobIds}
        modes={asset.load_modes}
      />
      <BackfillDialog
        key={`backfill:${env}:${asset.id}`}
        {...shared}
        open={dialog === 'backfill'}
        jobs={jobIds}
      />
      <AddAuditDialog
        key={`audit:${env}:${asset.id}`}
        {...shared}
        open={dialog === 'audit'}
        columns={asset.columns}
      />
    </>
  )
}

type BodyProps = {
  page: TableView
  onTab: (tab: TableTab) => void
  onDialog: (dialog: TableDialog) => void
  /** Beside the list: shows another table there. */
  onOpen?: (id: string) => void
  column?: string
  onColumn?: (name: string | undefined) => void
}

function Overview({
  page,
  about,
  onTab,
  onDialog,
  onOpen,
  column,
  onColumn = () => undefined,
}: BodyProps & {
  about: React.ComponentProps<typeof OverviewPage>['about']
}) {
  const { asset, env } = page
  const parts = useTableParts(env, asset, onOpen ? 12 : 60)
  const shared = {
    asset,
    about,
    parts,
    env,
    onTab,
    onAddCheck: canCheck(page) ? () => onDialog('audit') : null,
  }
  return onOpen ? (
    <OverviewPane {...shared} onOpen={onOpen} />
  ) : (
    <OverviewPage
      {...shared}
      jobs={page.jobs.map((job) => job.id)}
      column={column}
      onColumn={onColumn}
    />
  )
}

/** The part of a table that someone opened. */
export function TableBody(props: BodyProps) {
  const { page, onDialog } = props
  const { asset, env } = page
  const router = useRouter()
  const again = () => void router.invalidate()
  switch (page.kind) {
    case 'overview':
      return <Overview key={asset.id} {...props} about={page.about} />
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
          onChanged={again}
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
              disabled={!canCheck(page)}
              onClick={() => onDialog('audit')}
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
        <div className="p-3 lg:p-4">
          <EmptyState
            title="This part could not be read"
            action={
              <Button variant="outline" onClick={again}>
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

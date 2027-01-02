/** Everything that can be opened about a table and done to it, on its page and beside the list. */
import * as React from 'react'
import { Link, useNavigate, useRouter } from '@tanstack/react-router'
import {
  CodeIcon,
  EllipsisIcon,
  HistoryIcon,
  MessageSquareTextIcon,
  NetworkIcon,
  PencilIcon,
  PlusIcon,
  PowerIcon,
  RotateCwIcon,
} from 'lucide-react'
import { tabsOf } from '@/lib/data/api/assets'
import { hiddenHere, inSql } from '@/lib/table-facts'
import { PersonalDataOf } from '@/components/access/personal-data'
import { AccessTab } from '@/components/assets/access'
import { AddAuditDialog } from '@/components/assets/add-audit-dialog'
import { BackfillDialog } from '@/components/assets/backfill-dialog'
import { ChecksTab } from '@/components/assets/checks'
import { ColumnsTab } from '@/components/assets/columns'
import { HistoryTab } from '@/components/assets/history'
import { MaterializeDialog } from '@/components/assets/materialize-dialog'
import { ExportedOverview } from '@/components/assets/exported'
import {
  OverviewPage,
  OverviewPane,
  unknownTable,
} from '@/components/assets/overview'
import {
  TurnOffDialog,
  TurnedOffNotice,
  useMayTurnOff,
} from '@/components/assets/turned-off'
import { useTableParts } from '@/components/assets/parts'
import { DataTab } from '@/components/assets/rows'
import { WhereFromTab } from '@/components/assets/where-from'
import { ReportDialog, useAskingIn } from '@/components/problems/dialogs'
import { useActionPermission } from '@/components/phlo/action-availability'
import { ExtensionSlots } from '@/components/phlo/extension-slots'
import { PanelUnavailable } from '@/components/phlo/states'
import { ListButton } from '@/components/tables/lists'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Said } from '@/components/ui/notice'
import { ListPad } from '@/components/ui/split'
import { TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useStartedRuns } from '@/lib/use-started-runs'
import { IfPage } from '@/components/phlo/if-page'
import { useCapabilityPage } from '@/lib/capability-pages'
import type { assetTabSchema, getAssetDetail } from '@/lib/data/api/assets'
import type { z } from 'zod'
import type { Asked } from '@/components/problems/dialogs'
import type { AssetKind } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

export type TableView = Awaited<ReturnType<typeof getAssetDetail>>
export type TableTab = z.infer<typeof assetTabSchema>
export type TableDialog =
  'materialize' | 'backfill' | 'audit' | 'off' | 'report'

const labels = {
  overview: 'Overview',
  data: 'Data',
  columns: 'Columns',
  lineage: 'Where it comes from',
  history: 'History',
  checks: 'Checks',
  access: 'Who can see it',
} satisfies Record<TableTab, string>

export function TableTabs({ tab, kind }: { tab: TableTab; kind: AssetKind }) {
  const tabs = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    tabs.current
      ?.querySelector('[data-active]')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [tab])
  return (
    <TabsList ref={tabs} aria-label={`Parts of this ${kind}`}>
      {tabsOf(kind).map((value) => (
        <TabsTrigger key={value} value={value}>
          {labels[value]}
        </TabsTrigger>
      ))}
    </TabsList>
  )
}

const canCheck = ({ asset }: TableView) => asset.columns.length > 0
/** Why it cannot be loaded now, if that is so. */
const notLoaded = ({ asset, jobs }: TableView) =>
  asset.turned_off
    ? 'It’s turned off.'
    : asset.is_source || !jobs.length
      ? asset.exported
        ? 'No job writes this file.'
        : 'No job loads this table.'
      : undefined

function ReportButton({ env, onClick }: { env: Env; onClick: () => void }) {
  const mayReport = useActionPermission('v1_problem_report').allowed
  const asks = useAskingIn(env).length > 0
  return mayReport ? (
    <Button variant="outline" onClick={onClick}>
      <MessageSquareTextIcon /> {asks ? 'Report or ask' : 'Report a problem'}
    </Button>
  ) : null
}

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
  const why = notLoaded(page)
  const loads = !why
  const mayTurnOff = useMayTurnOff() && !asset.is_source
  const hasModels = Boolean(useCapabilityPage('models'))
  const report = <ReportButton env={env} onClick={() => open('report')} />
  const openIt = compact ? (
    <Link
      to="/assets/$assetId"
      params={{ assetId: asset.id }}
      search={{ env }}
      className={buttonVariants({ variant: 'outline' })}
    >
      Open
    </Link>
  ) : null
  if (asset.exported)
    return (
      <>
        <ExtensionSlots slotId="asset.detail.actions" props={{ asset, env }} />
        <Link
          to="/map"
          search={{ env, table: asset.id }}
          className={buttonVariants({ variant: 'outline' })}
        >
          <NetworkIcon /> Map
        </Link>
        {report}
        {openIt}
        {mayTurnOff && !asset.turned_off ? (
          <Button variant="outline" onClick={() => open('off')}>
            <PowerIcon /> Turn off
          </Button>
        ) : null}
        <Button
          disabled={!loads}
          title={why}
          onClick={() => open('materialize')}
        >
          <RotateCwIcon />
          {asset.exported.goes_to.length ? 'Send now' : 'Write it now'}
        </Button>
      </>
    )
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
          {asset.transform && hasModels ? (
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
          {mayTurnOff ? (
            <DropdownMenuItem onClick={() => open('off')}>
              <PowerIcon className="size-4" />{' '}
              {asset.turned_off ? 'Turn on' : 'Turn off'}
            </DropdownMenuItem>
          ) : null}
        </DropdownMenuContent>
      </DropdownMenu>
      {report}
      <ListButton env={env} asset={asset.id} compact={compact} />
      {openIt}
      <Button
        variant="outline"
        disabled={!loads}
        title={why}
        onClick={() => open('materialize')}
      >
        <RotateCwIcon /> Update now
      </Button>
      <IfPage name="query">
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
          <CodeIcon /> Open in Query
        </Link>
      </IfPage>
    </>
  )
}

export function TableDialogs({
  page: { asset, jobs, env },
  dialog,
  onAsked,
  onClose,
}: {
  page: TableView
  dialog: TableDialog | undefined
  onAsked?: (asked: Asked) => void
  onClose: () => void
}) {
  const jobIds = jobs.map((job) => job.id)
  const onStarted = useStartedRuns(env)
  const shared = { onClose, assetId: asset.id, env }
  return (
    <>
      <MaterializeDialog
        key={`${env}:${asset.id}`}
        {...shared}
        onStarted={onStarted}
        open={dialog === 'materialize'}
        jobs={jobIds}
        modes={asset.load_modes}
        sendsTo={asset.exported?.goes_to.map(({ name }) => name)}
      />
      <ReportDialog
        env={env}
        table={asset.id}
        owner={asset.owner ?? null}
        open={dialog === 'report'}
        onAsked={onAsked}
        onClose={onClose}
      />
      <TurnOffDialog
        key={`off:${env}:${asset.id}`}
        env={env}
        what={{ asset_ids: [asset.id] }}
        name={asset.id}
        off={asset.turned_off}
        file={asset.exported !== null}
        open={dialog === 'off'}
        onClose={onClose}
      />
      {asset.exported ? null : (
        <>
          <BackfillDialog
            key={`backfill:${env}:${asset.id}`}
            {...shared}
            onStarted={onStarted}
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
      )}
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

/** The part of a table that someone opened, below what counts for all of them. */
export function TableBody(props: BodyProps) {
  const { asset, env } = props.page
  return (
    <>
      {asset.turned_off ? (
        <TurnedOffNotice
          env={env}
          table={asset.id}
          file={asset.exported !== null}
        />
      ) : null}
      <OpenPart {...props} />
    </>
  )
}

function OpenPart(props: BodyProps) {
  const { page, onDialog } = props
  const { asset, env } = page
  const router = useRouter()
  const again = () => void router.invalidate()
  switch (page.kind) {
    case 'overview':
      return asset.exported ? (
        <ExportedOverview
          asset={asset}
          exported={asset.exported}
          about={page.about}
          env={env}
          onOpen={props.onOpen}
        />
      ) : (
        <Overview key={asset.id} {...props} about={page.about} />
      )
    case 'data':
      if (!page.data)
        return (
          <ListPad>
            <Said>{unknownTable}</Said>
          </ListPad>
        )
      return (
        <DataTab
          key={asset.id}
          asset={asset}
          first={page.data}
          hidden={hiddenHere(page.access, asset.columns)}
        />
      )
    case 'columns':
      return (
        <ColumnsTab
          key={asset.id}
          asset={asset}
          history={page.history}
          hidden={hiddenHere(page.access, asset.columns)}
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
          kept={asset.exported?.kept_in}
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
        >
          {page.access ? (
            <PersonalDataOf env={env} table={page.access.table_name} />
          ) : null}
        </AccessTab>
      )
    case 'unavailable':
      return (
        <div className="p-3 @two/page:p-4">
          <PanelUnavailable
            title="This part"
            status="could not be read"
            message={page.message}
          />
        </div>
      )
  }
}

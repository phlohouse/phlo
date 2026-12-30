/** One report as its readers see it, with what its author can do to it. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { EllipsisIcon, PanelRightIcon } from 'lucide-react'
import { z } from 'zod'
import { ReportDetails } from '@/components/reports/report-details'
import { ReportFrame } from '@/components/reports/report-page'
import { ShareDialog } from '@/components/reports/share-dialog'
import { useActionPermission } from '@/components/phlo/action-availability'
import { ActionButton } from '@/components/phlo/action-button'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, Missing, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Notice } from '@/components/ui/notice'
import { Split } from '@/components/ui/split'
import {
  buildReport,
  deleteReport,
  getReport,
  getReportPage,
  saveReport,
} from '@/lib/data/api/reports'
import { getTableAbout } from '@/lib/data/api/tables'
import { startSettings } from '@/lib/reports'
import { ago, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { errorWords } from '@/lib/words'
import { requirePage } from '@/lib/capability-pages'
import type { Report } from '@/lib/data/api/reports'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/reports/$name/')({
  validateSearch: z.object({
    /** An older build than the current one. */
    build: z.string().optional().catch(undefined),
    details: z.boolean().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params, deps, context }) => {
    requirePage('reports', context)
    return {
      report: await getReport({ data: { env: deps.env, name: params.name } }),
      now: new Date().toISOString(),
    }
  },
  head: ({ loaderData, params }) => ({
    meta: [
      { title: `${loaderData?.report.summary.title ?? params.name} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such report for you"
      action={<Link to="/reports">See your reports</Link>}
    >
      It was deleted or renamed, or its author has not shared it with you.
    </Missing>
  ),
  component: OpenReport,
})

/** Gets a PDF, and says why when there is none. Printing one can take a while. */
async function download(env: Env, name: string, build: string) {
  const answer = await fetch(
    `/io/reports/${encodeURIComponent(name)}/pdf?${new URLSearchParams({ env, build })}`,
  )
  if (!answer.ok) {
    const said: unknown = await answer.json().catch(() => null)
    const parsed = z
      .object({ error: z.object({ message: z.string() }) })
      .safeParse(said)
    throw new Error(
      parsed.success ? parsed.data.error.message : 'The PDF was not made.',
    )
  }
  const url = URL.createObjectURL(await answer.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = `${name}.pdf`
  link.click()
  URL.revokeObjectURL(url)
}

const isBuilding = (about: TableAbout | null) =>
  about?.runs.some(({ state }) => state === 'running' || state === 'waiting') ??
  false

/** What stands between the page and the text that its author wrote, most urgent first. */
function News({
  report,
  about,
  env,
}: {
  report: Report
  about: TableAbout | null
  env: Env
}) {
  const { summary, warnings } = report
  if (summary.problem)
    return (
      <Notice tone="bad" strip className="border-t-0 whitespace-pre-wrap">
        {summary.can_edit
          ? `Its file has a mistake, so it is not updated. ${summary.problem}`
          : 'It is not updated at the moment. Its author can see why.'}
      </Notice>
    )
  if (!summary.can_edit) return null
  const stop = about?.stopped_by
  if (isBuilding(about))
    return (
      <Notice tone="info" strip className="border-t-0">
        It is being built now. This page shows it once it is done.
      </Notice>
    )
  if (stop)
    return (
      <Notice tone="bad" strip className="border-t-0">
        The last build failed:{' '}
        <Link
          to="/runs/causes/$causeId"
          params={{ causeId: stop.reason_id }}
          search={{ env }}
          className="underline"
        >
          {stop.title}
        </Link>
      </Notice>
    )
  if (report.changed_elsewhere)
    return (
      <Notice tone="warn" strip className="border-t-0">
        Its file was changed outside Observatory, so it is built without
        anyone’s own access. Look at it under Edit, and save it to use yours.
      </Notice>
    )
  if (report.waiting_for_build)
    return (
      <Notice tone="info" strip className="border-t-0">
        {report.builds.length
          ? 'This is still the build from before the last change. The new one follows by itself.'
          : 'Its first build follows by itself.'}
      </Notice>
    )
  if (warnings.length)
    return (
      <Notice tone="warn" strip className="border-t-0">
        {warnings.join(' ')}
      </Notice>
    )
  return null
}

type Asked = 'share' | 'delete'

function More({
  report,
  env,
  onAsk,
  onError,
}: {
  report: Report
  env: Env
  onAsk: (asked: Asked) => void
  onError: (error: string | null) => void
}) {
  const router = useRouter()
  const { name, can_edit: canEdit, can_manage: canManage } = report.summary
  const mayBuild = useActionPermission('v1_report_build')
  const mayDelete = useActionPermission('v1_report_delete').allowed
  const build = async () => {
    onError(null)
    try {
      const answer = await buildReport({ data: { env, name } })
      if (answer.state === 'refused') onError(answer.message)
      await router.invalidate()
    } catch (reason) {
      onError(errorWords(reason))
    }
  }
  if (!canEdit) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="More for this report"
        className={buttonVariants({ variant: 'ghost', size: 'icon' })}
      >
        <EllipsisIcon />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem
          disabled={!mayBuild.allowed}
          title={mayBuild.reason ?? undefined}
          onClick={() => void build()}
        >
          Build it now
        </DropdownMenuItem>
        {canManage ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              disabled={!mayDelete}
              onClick={() => onAsk('delete')}
            >
              Delete it
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function DeleteReport({
  report,
  onDelete,
  onClose,
}: {
  report: Report
  onDelete: () => Promise<string | null>
  onClose: () => void
}) {
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Delete “{report.summary.title}”?</DialogTitle>
          <DialogDescription>
            Its file and all its builds go, for everyone it is shared with. The
            tables it reads stay as they are.
          </DialogDescription>
        </DialogHeader>
        {error ? (
          <DialogBody>
            <Notice tone="bad">{error}</Notice>
          </DialogBody>
        ) : null}
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() => {
              setBusy(true)
              void onDelete().then((failure) => {
                setBusy(false)
                setError(failure)
              })
            }}
          >
            {busy ? 'Deleting…' : 'Delete it'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The page of a build. The one before it stays until the new one is there. */
function Shown({
  env,
  name,
  title,
  build,
}: {
  env: Env
  name: string
  title: string
  build: string
}) {
  const page = useRead(
    ['report-page', env, name, build],
    () => getReportPage({ data: { env, name, build } }),
    true,
    // A build never changes.
    { withPage: false },
  )
  if (page.value !== null)
    return <ReportFrame key={build} title={title} html={page.value} />
  if (page.error)
    return (
      <PageBody>
        <Notice tone="bad" data-check="unread">
          {page.error}
        </Notice>
      </PageBody>
    )
  return <PageSkeleton />
}

/** Makes the PDF of a build, which can take a while. */
function PdfButton({
  env,
  name,
  build,
  onError,
}: {
  env: Env
  name: string
  build: string
  onError: (error: string | null) => void
}) {
  const [printing, setPrinting] = React.useState(false)
  const print = async () => {
    setPrinting(true)
    onError(null)
    try {
      await download(env, name, build)
    } catch (reason) {
      onError(errorWords(reason))
    }
    setPrinting(false)
  }
  return (
    <Button variant="outline" disabled={printing} onClick={() => void print()}>
      {printing ? 'Making it…' : 'PDF'}
    </Button>
  )
}

type Changing = {
  report: Report
  env: Env
  onAsk: (asked: Asked | null) => void
}

/** What only its author, and whoever may change it, can do. */
function Changes({
  onError,
  ...rest
}: Changing & { onError: (error: string | null) => void }) {
  const { summary, text } = rest.report
  if (!summary.can_edit) return null
  return (
    <>
      {summary.can_manage && text !== null ? (
        <ActionButton
          operation="v1_report_save"
          variant="outline"
          onClick={() => rest.onAsk('share')}
        >
          Share
        </ActionButton>
      ) : null}
      <Link
        to="/reports/$name/edit"
        params={{ name: summary.name }}
        search={{ env: rest.env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Edit
      </Link>
      <More {...rest} onError={onError} />
    </>
  )
}

/** The answer of a change: what is wrong with it, or null after what follows is done. */
async function settle(
  change: Promise<{ state: 'ok' } | { state: 'refused'; message: string }>,
  then: () => Promise<void>,
) {
  try {
    const answer = await change
    if (answer.state === 'refused') return answer.message
    await then()
    return null
  } catch (reason) {
    return errorWords(reason)
  }
}

function Dialogs({
  report,
  env,
  asked,
  onAsk,
}: Changing & { asked: Asked | null }) {
  const navigate = Route.useNavigate()
  const router = useRouter()
  const { name } = report.summary
  const { text, digest } = report
  if (asked === 'share' && text !== null)
    return (
      <ShareDialog
        env={env}
        report={report}
        settings={report.settings ?? startSettings}
        onClose={() => onAsk(null)}
        onSave={(settings) =>
          settle(
            saveReport({ data: { env, name, text, digest, settings } }),
            () => router.invalidate(),
          )
        }
      />
    )
  if (asked === 'delete')
    return (
      <DeleteReport
        report={report}
        onClose={() => onAsk(null)}
        onDelete={() =>
          settle(
            deleteReport({ data: { env, name, digest: digest ?? '' } }),
            () => navigate({ to: '/reports', search: { env } }),
          )
        }
      />
    )
  return null
}

const NotBuilt = ({ canEdit }: { canEdit: boolean }) => (
  <PageBody>
    <EmptyState title="It is not built yet">
      {canEdit
        ? 'It is built by itself in a moment, and after that each time its tables load.'
        : 'Come back in a moment.'}
    </EmptyState>
  </PageBody>
)

function OpenReport() {
  const { report, now } = Route.useLoaderData()
  const { env, build: asked, details = false } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const [dialog, setDialog] = React.useState<Asked | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const { summary, builds } = report
  const { name, title } = summary
  const about = useRead(
    ['report-about', env, report.asset],
    () => getTableAbout({ data: { env, table: report.asset } }),
    summary.can_edit,
  ).value
  const waits = report.waiting_for_build || isBuilding(about)
  useRefresh(waits ? 3 : 30, dialog === null)
  const shown =
    builds.find((build) => build.id === asked) ??
    builds.find((build) => build.current)
  const show = (next: { build?: string; details?: boolean }) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace: true,
      resetScroll: false,
    })
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Reports', to: '/reports' }]}
        title={title}
        meta={
          shown ? (
            <span title={whenWords(shown.built_at, zone, now)}>
              {shown.current
                ? `Updated ${ago(shown.built_at, now)}`
                : `As it was ${whenWords(shown.built_at, zone, now)}`}
            </span>
          ) : undefined
        }
        actions={
          <>
            <Button
              variant="ghost"
              aria-pressed={details}
              onClick={() => show({ details: details ? undefined : true })}
            >
              <PanelRightIcon /> Details
            </Button>
            {shown ? (
              <PdfButton
                env={env}
                name={name}
                build={shown.id}
                onError={setError}
              />
            ) : null}
            <Changes
              report={report}
              env={env}
              onAsk={setDialog}
              onError={setError}
            />
          </>
        }
      />
      <Notice tone="bad" strip className="border-t-0">
        {error}
      </Notice>
      <News report={report} about={about} env={env} />
      <Split
        name="report-details"
        side="detail"
        picked={details}
        list={
          shown ? (
            <Shown env={env} name={name} title={title} build={shown.id} />
          ) : (
            <NotBuilt canEdit={summary.can_edit} />
          )
        }
        detail={
          details ? (
            <ReportDetails
              report={report}
              about={about}
              shown={shown?.id}
              env={env}
              now={now}
              onPick={(build) => show({ build })}
              onClose={() => show({ details: undefined })}
            />
          ) : undefined
        }
      />
      <Dialogs report={report} env={env} asked={dialog} onAsk={setDialog} />
    </>
  )
}

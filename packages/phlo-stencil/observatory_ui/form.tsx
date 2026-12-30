/** The workbooks with one layout: which of them fit, what phlo reads in each, and their tables. */
import {
  ActionButton,
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Line,
  Lines,
  ListPad,
  ListStrip,
  Notice,
  PageHeader,
  PageSkeleton,
  PickFile,
  PickHeader,
  PickLine,
  PickLines,
  Said,
  Split,
  ago,
  buttonVariants,
  counted,
  errorWords,
  getTableAbout,
  leadsTo,
  listed,
  moment,
  readAgain,
  useActionPermission,
  usePicked,
  useRead,
  useRefresh,
  useTimeZone,
} from '@phlo/observatory'
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { CheckIcon, EllipsisIcon, TriangleAlertIcon } from 'lucide-react'
import {
  addWorkbook,
  excel,
  getWorkbook,
  getWorkbookLayout,
  leaveWorkbooksOut,
  setWorkbookAside,
  takeWorkbooksBack,
  workbookFile,
} from './api'
import { layoutWords, layouts, sorted, word } from './words'
import { NoLayout } from './none'
import { useWorkbooks } from './use-workbooks'
import { WorkbookLooked } from './workbook-look'
import type { PageProps } from './words'
import type { TableAbout } from '@phlo/observatory'
import type { WorkbookFile, WorkbookLayout } from './api'

const going = (about: TableAbout | null, run: string | undefined) =>
  about?.runs.some(({ state }) => state === 'running' || state === 'waiting') ||
  // A load that was just started takes a moment to be known.
  (run !== undefined &&
    about !== null &&
    !about.runs.some(({ run_id: id }) => id === run))

const isOrAre = (count: number) => (count === 1 ? 'is' : 'are')

/** How the last load went, when there is something to know about it. */
function News({
  env,
  layout,
  about,
  loading,
}: {
  env: string
  layout: WorkbookLayout
  about: TableAbout | null
  loading: boolean
}) {
  const stop = about?.stopped_by
  if (layout.problem)
    return (
      <Notice tone="bad" strip className="border-t-0">
        This layout has a mistake, so nothing is loaded. {layout.problem}
      </Notice>
    )
  if (loading)
    return (
      <Notice tone="info" strip className="border-t-0">
        phlo is loading them now. This page changes by itself when it is done.
      </Notice>
    )
  const { wrong, leftOut, fit } = sorted(layout.files)
  if (layout.loaded && wrong.length)
    return (
      <Notice tone="warn" strip className="border-t-0">
        <span className="font-medium">
          {counted(wrong.length, 'workbook')}{' '}
          {wrong.length === 1 ? 'does' : 'do'} not fit, so phlo is waiting.
        </span>{' '}
        {fit.length
          ? 'You can load the rest. What does not fit stays on this page until it is corrected.'
          : 'The tables stay as they are.'}
      </Notice>
    )
  if (stop)
    return (
      <Notice tone="bad" strip className="border-t-0">
        The last load failed, so the tables are as they were:{' '}
        <Link
          to="/runs/$runId"
          params={{ runId: stop.run_id }}
          search={{ env }}
          className="underline"
        >
          {stop.title}
        </Link>
      </Notice>
    )
  if (!layout.loaded)
    return (
      <Notice tone="info" strip className="border-t-0">
        The project has this layout, and nothing loads workbooks with it from
        here yet. Add one to make its tables.
      </Notice>
    )
  if (leftOut.length)
    return (
      <Notice tone="warn" strip className="border-t-0">
        <span className="font-medium">
          {counted(leftOut.length, 'workbook')} {isOrAre(leftOut.length)} not in
          the tables:
        </span>{' '}
        {listed(leftOut.map(({ name }) => name))}
      </Notice>
    )
  return null
}

function Shown({
  env,
  name,
  file,
}: {
  env: string
  name: string
  file: WorkbookFile
}) {
  const read = useRead(
    ['workbook', env, name, file.name, file.modified_at],
    () => getWorkbook({ env, name, file: file.name }),
    true,
    { withPage: false },
  )
  const { value, error } = read
  const failure = value?.state === 'refused' ? value.message : error
  if (failure)
    return (
      <ListPad>
        <Notice tone="bad" data-check="unread">
          {failure}
        </Notice>
      </ListPad>
    )
  return value?.state === 'ok' ? (
    <WorkbookLooked look={value.data} />
  ) : (
    <PageSkeleton />
  )
}

/** The tables that the workbooks fill. */
const Tables = ({ env, layout }: { env: string; layout: WorkbookLayout }) => (
  <>
    <ListStrip title="Tables" level={3}>
      {sorted(layout.files).leftOut.length
        ? `${counted(sorted(layout.files).leftOut.length, 'workbook')} left out`
        : null}
    </ListStrip>
    <ListPad>
      <Lines label="Tables">
        {layout.tables.map(({ table, asset_id: assetId }) => (
          <Line key={table}>
            {layout.loaded ? (
              <Link
                to="/assets/$assetId"
                params={{ assetId }}
                search={{ env }}
                className="font-mono text-[12.5px]"
              >
                {table}
              </Link>
            ) : (
              <span className="font-mono text-[12.5px]">{table}</span>
            )}
          </Line>
        ))}
      </Lines>
    </ListPad>
  </>
)

function TakeBack({
  env,
  layout,
  onClose,
}: {
  env: string
  layout: WorkbookLayout
  onClose: () => void
}) {
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const { name, tables, files, folder } = layout
  const take = async () => {
    setBusy(true)
    setError(null)
    try {
      const answer = await takeWorkbooksBack({ env, name })
      if (answer.state === 'refused') setError(answer.message)
      else {
        void readAgain('workbooks', env)
        await navigate({ to: '/sources', search: { env, tab: 'workbooks' } })
      }
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Take {name} back?</DialogTitle>
          <DialogDescription>
            phlo removes {listed(tables.map(({ table }) => table))} and stops
            loading {folder}. The {counted(files.length, 'workbook')} and the
            layout are kept in inbox/taken-back.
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
            onClick={() => void take()}
          >
            {busy ? 'Taking it back…' : 'Take it back'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Loads them all. While some do not fit, it takes someone to load without those. */
function LoadButton({
  env,
  layout: { name, problem, files },
  work: { doing, load },
}: {
  env: string
  layout: WorkbookLayout
  work: ReturnType<typeof useWorkbooks>
}) {
  const { wrong, fit } = sorted(files)
  const misfits = wrong.map((file) => file.name)
  const without = wrong.length > 0 && fit.length > 0
  return (
    <ActionButton
      operation={without ? 'v1_workbooks_leave_out' : 'v1_workbook_load'}
      disabled={doing !== null || problem !== null || !fit.length}
      title={without ? `Without ${listed(misfits)}` : undefined}
      onClick={() =>
        void load(
          name,
          without
            ? () => leaveWorkbooksOut({ env, name, files: misfits })
            : undefined,
        )
      }
    >
      {doing === 'load'
        ? 'Starting…'
        : without
          ? `Load the ${fit.length} that ${fit.length === 1 ? 'fits' : 'fit'}`
          : 'Load now'}
    </ActionButton>
  )
}

/** What can be done with all of the workbooks. */
function Actions({
  env,
  layout,
  file,
  work,
  onTakeBack,
}: {
  env: string
  layout: WorkbookLayout
  file?: string
  work: ReturnType<typeof useWorkbooks>
  onTakeBack: () => void
}) {
  const { name, loaded, problem, files } = layout
  const { doing, load, setError } = work
  const mayAdd = useActionPermission('v1_workbook_add')
  const mayChange = useActionPermission('v1_workbook_layout_save').allowed
  const mayUndo = useActionPermission('v1_workbook_layout_undo')
  return (
    <>
      <PickFile
        kind={excel}
        variant="outline"
        disabled={doing !== null || problem !== null || !mayAdd.allowed}
        title={mayAdd.reason ?? undefined}
        onProblem={setError}
        onPick={(chosen) =>
          void load(name, () =>
            addWorkbook({
              // A corrected workbook takes the place of the one before it.
              env,
              name,
              file: chosen,
              replace: files.some((item) => item.name === chosen.name),
            }),
          )
        }
      >
        {doing === 'change' ? 'Adding it…' : 'Add a workbook'}
      </PickFile>
      {files.length && !problem && mayChange ? (
        <Link
          {...leadsTo(`/workbooks/${name}/edit`, { env, file })}
          className={buttonVariants({ variant: 'outline' })}
        >
          Change the layout
        </Link>
      ) : null}
      {loaded ? <LoadButton env={env} layout={layout} work={work} /> : null}
      {mayUndo.allowed ? (
        <DropdownMenu>
          <DropdownMenuTrigger
            aria-label="More for these workbooks"
            className={buttonVariants({ variant: 'ghost', size: 'icon' })}
          >
            <EllipsisIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onClick={onTakeBack}>
              Take the tables back
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </>
  )
}

function Files({
  label,
  files,
  picked,
  now,
  onPick,
}: {
  label: string
  files: Array<WorkbookFile>
  picked: string | undefined
  now: string
  onPick: (file: string) => void
}) {
  const zone = useTimeZone()
  return (
    <PickLines label={label}>
      {files.map((file) => (
        <PickLine
          key={file.name}
          mark={
            file.problems.length ? (
              <TriangleAlertIcon
                className="size-3.5 text-bad-text"
                aria-label="To correct"
              />
            ) : (
              <CheckIcon className="size-3.5 text-ok-text" aria-label="Fits" />
            )
          }
          title={file.name}
          when={moment(file.modified_at, zone, now)}
          picked={file.name === picked}
          onPick={() => onPick(file.name)}
        >
          {file.problems.length
            ? `${counted(file.problems.length, 'thing')} to correct`
            : null}
        </PickLine>
      ))}
    </PickLines>
  )
}

type Group = { title: string; files: Array<WorkbookFile> }

/** What to do first is at the top. */
function grouped(files: Array<WorkbookFile>): Array<Group> {
  const { wrong, leftOut, fit } = sorted(files)
  return [
    { title: 'To correct', files: wrong },
    { title: 'Not in the tables', files: leftOut },
    { title: wrong.length ? 'Ready to load' : 'In the folder', files: fit },
  ].filter((group) => group.files.length)
}

/** The parts have a title only when there is more than one. */
const Groups = ({
  groups,
  ...props
}: Omit<React.ComponentProps<typeof Files>, 'label' | 'files'> & {
  groups: Array<Group>
}) =>
  groups.map(({ title, files }) => (
    <React.Fragment key={title}>
      {groups.length > 1 ? (
        <ListStrip title={title}>{files.length}</ListStrip>
      ) : null}
      <Files label={title} files={files} {...props} />
    </React.Fragment>
  ))

function FileHeader({
  env,
  name,
  file,
  busy,
  picking,
  onBack,
  onAside,
}: {
  env: string
  name: string
  file: WorkbookFile
  busy: boolean
  picking: { previous?: () => void; next?: () => void }
  onBack: () => void
  onAside: () => void
}) {
  return (
    <PickHeader
      title={file.name}
      previous={picking.previous}
      next={picking.next}
      onBack={onBack}
      actions={
        <>
          <a
            href={workbookFile({ env, name, file: file.name })}
            download={file.name}
            className={buttonVariants({
              variant: 'outline',
              size: 'sm',
            })}
          >
            Download
          </a>
          <ActionButton
            operation="v1_workbook_set_aside"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={onAside}
          >
            Leave it out for good
          </ActionButton>
        </>
      }
    >
      {file.problems.length
        ? `${file.left_out ? 'It is not in the tables. ' : ''}Correct it in Excel and add it again. Left out for good, its file is moved to inbox/taken-back.`
        : null}
    </PickHeader>
  )
}

/** The workbooks of one layout, read again with the page around them. */
export function Form({
  env,
  name,
  search,
}: Omit<PageProps, 'path'> & { name: string }) {
  const { value, error } = useRead(['workbooks', env, name], async () => ({
    answer: await getWorkbookLayout({ env, name }),
    now: new Date().toISOString(),
  }))
  if (!value && !error) return <PageSkeleton />
  if (value?.answer.state === 'ok')
    return (
      <Workbooks
        env={env}
        layout={value.answer.data}
        now={value.now}
        asked={word(search.file)}
        run={word(search.run)}
      />
    )
  return <NoLayout env={env} answer={value?.answer} error={error} />
}

function Workbooks({
  env,
  layout,
  now,
  asked,
  run,
}: {
  env: string
  layout: WorkbookLayout
  now: string
  /** The workbook that is open. */
  asked: string | undefined
  /** The load that was just started. */
  run: string | undefined
}) {
  const navigate = useNavigate()
  const [leaving, setLeaving] = React.useState(false)
  const work = useWorkbooks(env)
  const { name, folder, loaded } = layout
  const groups = grouped(layout.files)
  const files = groups.flatMap((group) => group.files)
  const first = layout.tables[0]
  const about = useRead(
    ['workbook-tables', env, first?.asset_id],
    () => getTableAbout({ data: { env, table: first?.asset_id ?? '' } }),
    loaded && first !== undefined,
  ).value
  const loading = loaded && Boolean(going(about, run))
  useRefresh(loading ? 3 : 30, work.doing === null)
  const show = (file: string | undefined) =>
    void navigate({
      ...leadsTo(`/workbooks/${name}`, { env, run, file }),
      replace: asked !== undefined && file !== undefined,
      resetScroll: false,
    })
  const picking = usePicked(files, (file) => file.name, asked, show)
  const shown = picking.row
  const updated = about?.table.updated_at
  const aside = async (file: string) => {
    work.setError(null)
    try {
      const answer = await setWorkbookAside({ env, name, file })
      if (answer.state === 'refused') work.setError(answer.message)
      await navigate({
        ...leadsTo(`/workbooks/${name}`, { env }),
        replace: true,
      })
      await readAgain('workbooks', env)
    } catch (reason) {
      work.setError(errorWords(reason))
    }
  }
  return (
    <>
      <PageHeader
        crumbs={[layouts]}
        title={name}
        meta={
          layout.problem
            ? undefined
            : `${layoutWords(layout)}${updated ? ` · loaded ${ago(updated, now)}` : ''}`
        }
        actions={
          <Actions
            env={env}
            layout={layout}
            file={shown?.name}
            work={work}
            onTakeBack={() => setLeaving(true)}
          />
        }
      />
      <Notice tone="bad" strip className="border-t-0">
        {work.error}
      </Notice>
      <News env={env} layout={layout} about={about} loading={loading} />
      <Split
        name="workbooks"
        side="slim"
        picked={asked !== undefined && shown !== undefined}
        list={
          <>
            <Groups
              groups={groups}
              picked={picking.id}
              now={now}
              onPick={show}
            />
            <ListPad>
              <Said>
                {files.length ? 'New workbooks go in ' : 'There are none in '}
                <code className="font-mono text-[12.5px]">{folder}</code>
                {loaded
                  ? '. phlo looks there every minute, and loads them when all of them fit.'
                  : '.'}
              </Said>
            </ListPad>
            {layout.tables.length ? <Tables env={env} layout={layout} /> : null}
          </>
        }
        detail={
          shown ? (
            <>
              <FileHeader
                env={env}
                name={name}
                file={shown}
                busy={work.doing !== null}
                picking={picking}
                onBack={() => show(undefined)}
                onAside={() => void aside(shown.name)}
              />
              <Shown key={shown.name} env={env} name={name} file={shown} />
            </>
          ) : undefined
        }
      />
      {leaving ? (
        <TakeBack env={env} layout={layout} onClose={() => setLeaving(false)} />
      ) : null}
    </>
  )
}

/** A table that was just made from a file: how the load went, and what is in it. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  getRouteApi,
  useNavigate,
  useRouter,
} from '@tanstack/react-router'
import { CheckIcon, LoaderCircleIcon } from 'lucide-react'
import { z } from 'zod'
import { getRunPage } from '@/lib/data/api/activity'
import {
  getFileTable,
  getFirstRows,
  takeTableBack,
} from '@/lib/data/api/file-tables'
import {
  countByKind,
  dateWords,
  exampleCheck,
  fileTableSummary,
  fromFiles,
  scheduleWords,
  things,
} from '@/lib/file-tables'
import { forgetRecent } from '@/lib/recent'
import { ago, moment, span, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, errorWords, number, sentence } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { Bars } from '@/components/ui/bars'
import {
  Beside,
  InOrder,
  NextCard,
  Quiet,
  StepOf,
  WithNext,
} from '@/components/file-tables/path'
import { useAnswer } from '@/components/query/use-answer'
import { FilesLate } from '@/components/file-tables/late'
import { useLoad } from '@/components/file-tables/use-load'
import { later } from '@/components/file-tables/later'
import { TableOwner } from '@/components/assets/table-owner'
import { RowsGrid } from '@/components/assets/rows'
import { NoFileTable } from '@/components/file-tables/no-table'
import { DroppedHere } from '@/components/tables/dropped'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/separator'
import { Notice, Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { Facts } from '@/components/ui/facts'
import type { RunStory } from '@/lib/data/api/activity'
import type { FileTable, FileTablePage } from '@/lib/data/api/file-tables'
import type { Later } from '@/components/file-tables/later'
import type { AssetPreview } from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/')({
  validateSearch: z.object({ run: z.string().optional().catch(undefined) }),
  loaderDeps: ({ search }) => ({ env: search.env, run: search.run }),
  loader: async ({ params: { table }, deps: { env, run } }) => {
    const [page, story] = await Promise.all([
      getFileTable({ data: { env, table } }),
      run
        ? getRunPage({ data: { env, id: run } }).then(
            (found) => found.story,
            // It can take a moment before a run that was just started is known.
            () => null,
          )
        : null,
    ])
    const loaded = page.about?.table.updated_at != null
    return {
      env,
      page,
      story,
      run,
      rows:
        loaded && page.relation
          ? later(getFirstRows({ data: { env, id: page.file.asset_id } }))
          : null,
    }
  },
  head: ({ params }) => ({ meta: [{ title: `${params.table} · phlo` }] }),
  pendingComponent: PageSkeleton,
  notFoundComponent: NoFileTable,
  component: FirstTable,
})

function FirstTable() {
  const { page, story, run, rows } = Route.useLoaderData()
  const { file } = page
  const state = story?.run.state ?? (run === undefined ? null : 'waiting')
  const going = state === 'running' || state === 'waiting'
  // The table is read again once more after its run, until the catalog knows it.
  const settling = state === 'worked' && !rows
  useRefresh(going || settling ? 2 : 60)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Tables', to: '/assets' }]}
        title={<span className="font-mono text-[13px]">{file.table}</span>}
        actions={file.schedule ? undefined : <StepOf step={1} />}
      />
      {going || settling ? <Loading file={file} story={story} /> : <Settled />}
    </>
  )
}

type Failed = { run?: string; why?: string }

/** The load that failed: the one in the address, or else the table's last one. */
function failureOf(
  about: FileTablePage['about'],
  story: RunStory | null,
  run: string | undefined,
): Failed | null {
  if (run !== undefined)
    return story?.run.state === 'failed' || story?.run.state === 'cancelled'
      ? { run, why: story.reason?.title }
      : null
  return about?.table.state === 'stopped'
    ? { run: about.stopped_by?.run_id, why: about.stopped_by?.title }
    : null
}

/** How the table is when no load of it is going on. */
function Settled() {
  const { env, page, story, run, rows } = Route.useLoaderData()
  const { file, about, dropped } = page
  const failed = failureOf(about, story, run)
  const hasRows = about?.table.updated_at != null
  if (dropped) return <DroppedHere env={env} dropped={dropped} />
  if (!failed && hasRows)
    return <Loaded env={env} page={page} story={story} rows={rows} />
  return (
    <>
      <NotLoaded env={env} file={file} failed={failed} hasRows={hasRows} />
      {rows ? (
        <div className="px-3 pb-3 @two/page:px-4 @two/page:pb-4">
          <FirstRows file={file} total={page.rows} rows={rows} />
        </div>
      ) : null}
    </>
  )
}

function Loading({ file, story }: { file: FileTable; story: RunStory | null }) {
  const { one, many } = things(file.table)
  const stages = story?.tables[0]?.stages ?? []
  const written = stages.some(
    (stage) => stage.name === 'write' && stage.state === 'worked',
  )
  return (
    <Said
      tone="info"
      as="div"
      className="flex flex-col gap-4 px-3 py-3 @two/page:p-4"
    >
      <PageTitle
        title={
          many === file.table
            ? `Loading ${counted(file.row_count, one, many)}`
            : `Loading ${counted(file.row_count, one, many)} into ${file.table}`
        }
      >
        This usually takes a few seconds. The page changes by itself when it is
        done.
      </PageTitle>
      <InOrder
        items={[
          { title: 'phlo kept your file as it is', mark: 'ok' },
          {
            title: story
              ? 'It is reading and checking the rows'
              : 'It is about to start',
            mark: written ? 'ok' : 'none',
          },
          { title: 'You get a table' },
        ]}
      />
      <LoaderCircleIcon
        className="size-5 text-muted-foreground motion-safe:animate-spin"
        aria-hidden
      />
    </Said>
  )
}

function NotLoaded({
  env,
  file,
  failed,
  hasRows,
}: {
  env: Env
  file: FileTable
  /** The load that failed, with what is known of it. */
  failed: Failed | null
  hasRows: boolean
}) {
  const { doing, error, load } = useLoad(env, file.table)
  const { one, many } = things(file.table)
  const wrong = file.problem_count > 0
  return (
    <div className="flex flex-col items-start gap-4 px-3 py-3 @two/page:p-4">
      <PageTitle
        title={
          failed
            ? `${sentence(many)} didn’t load`
            : `${file.table} has not loaded yet`
        }
      >
        {failed
          ? hasRows
            ? 'Nothing was saved, so the table still has the rows of the load before it.'
            : 'Nothing was saved.'
          : `Its ${counted(file.row_count, one, many)} are ready to go in.`}
      </PageTitle>
      {failed?.why ? <Notice tone="bad">{failed.why}</Notice> : null}
      <div className="flex flex-wrap gap-2">
        {wrong ? (
          <Link
            to="/file-tables/$table/fix"
            params={{ table: file.table }}
            search={{ env }}
            className={buttonVariants()}
          >
            See the row and fix it
          </Link>
        ) : (
          <Button disabled={doing !== null} onClick={() => void load()}>
            {doing
              ? 'Starting the load…'
              : failed
                ? 'Load it again'
                : 'Load it'}
          </Button>
        )}
        {failed?.run ? (
          <Link
            to="/runs/$runId"
            params={{ runId: failed.run }}
            search={{ env }}
            className={buttonVariants({ variant: 'outline' })}
          >
            See every step
          </Link>
        ) : null}
        {hasRows ? null : <Remove env={env} file={file} />}
      </div>
      <Notice tone="bad">{error}</Notice>
    </div>
  )
}

function NextStep({ env, file }: { env: Env; file: FileTable }) {
  const { many } = things(file.table)
  const example = exampleCheck(file)
  return file.checks.length ? (
    <NextCard title={`${counted(file.checks.length, 'check')} turned on`}>
      <Quiet className="text-[13px]">
        phlo checks {many} each time, so mistakes never reach this table.
      </Quiet>
      <Link
        to="/file-tables/$table/ask"
        params={{ table: file.table }}
        search={{ env }}
        className={buttonVariants()}
      >
        Ask it a question
      </Link>
      <Link
        to="/file-tables/$table/checks"
        params={{ table: file.table }}
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Change the checks
      </Link>
    </NextCard>
  ) : (
    <NextCard title="Next, say what should always be true">
      <Quiet className="text-[13px]">
        {example ? `For example, that ${example}. ` : ''}phlo checks it each
        time, so mistakes never reach this table.
      </Quiet>
      <Link
        to="/file-tables/$table/checks"
        params={{ table: file.table }}
        search={{ env }}
        className={buttonVariants()}
      >
        Choose the checks
      </Link>
      <Link
        to="/file-tables/$table/ask"
        params={{ table: file.table }}
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Ask it a question first
      </Link>
    </NextCard>
  )
}

function About({
  env,
  page: { file, rows, about },
}: {
  env: Env
  page: FileTablePage
}) {
  const zone = useTimeZone()
  return (
    <Beside title="About this table">
      <Facts
        keyWidth={76}
        className="w-full text-[13px]"
        items={[
          [
            'From',
            <span key="from" className="[overflow-wrap:anywhere]">
              {fromFiles(file)}
            </span>,
          ],
          ['Columns', number(file.columns.length)],
          ['Rows', number(rows ?? file.row_count)],
          ...(file.set_aside_count
            ? [
                [
                  'Left aside',
                  `${counted(file.set_aside_count, 'row')}, until the file is corrected`,
                ] satisfies [string, string],
              ]
            : []),
          [
            'Owner',
            <TableOwner
              key="owner"
              env={env}
              table={file.asset_id}
              // Someone can have named another since the file was read.
              owner={about?.table.owned ? about.table.team : file.owner}
            />,
          ],
          [
            'New files',
            file.schedule
              ? scheduleWords(file.schedule)
              : about?.next_at
                ? `With the table’s next load, ${moment(about.next_at, zone, about.observed_at)}`
                : 'Only when you load it',
          ],
        ]}
      />
      <Link
        to="/assets/$assetId"
        params={{ assetId: file.asset_id }}
        search={{ env }}
      >
        Open the table’s own page
      </Link>
    </Beside>
  )
}

function Loaded({
  env,
  page,
  story,
  rows,
}: {
  env: Env
  page: FileTablePage
  story: RunStory | null
  rows: Later<AssetPreview> | null
}) {
  const { workspaceFeatures } = getRouteApi('/_app').useLoaderData()
  const { file, about, rows: tableRows, relation } = page
  const took = story?.run.duration_seconds
  const only = file.files.length === 1 && !file.schedule
  const kinds =
    relation && workspaceFeatures?.query !== false
      ? countByKind(file, relation)
      : null
  const updated = about?.table.updated_at
  return (
    <WithNext
      next={
        <>
          <NextStep env={env} file={file} />
          <About env={env} page={page} />
          <Beside title="Something look wrong?">
            <Quiet>
              You can remove the table, with every load of it. Your files are
              kept.
            </Quiet>
            <Remove env={env} file={file} />
          </Beside>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="m-0 flex items-center gap-2.5 text-[13px] text-ok-text">
          <span className="inline-flex size-5 items-center justify-center rounded-full bg-ok-soft">
            <CheckIcon className="size-3" aria-hidden />
          </span>
          {updated ? `Loaded ${ago(updated, about.observed_at)}` : 'Loaded'}
          {took == null ? '' : `, in ${span(took)}`}
        </p>
        <PageTitle
          title={
            only
              ? `Your table ${file.table} is ready`
              : about?.table.state === 'late'
                ? `${file.table} is behind`
                : `${file.table} is up to date`
          }
        >
          {fileTableSummary(file, tableRows)}
        </PageTitle>
        <FilesLate file={file} />
      </div>
      {rows ? <FirstRows file={file} total={tableRows} rows={rows} /> : null}
      {kinds ? <Kinds env={env} {...kinds} /> : null}
    </WithNext>
  )
}

function FirstRows({
  file,
  total,
  rows,
}: {
  file: FileTable
  /** How many rows the table has, when the lakehouse says. */
  total: number | null
  rows: Later<AssetPreview>
}) {
  const all = total ?? file.row_count
  const [answer, setAnswer] = React.useState<Awaited<typeof rows> | null>(null)
  React.useEffect(() => {
    let wanted = true
    void rows.then((found) => {
      if (wanted) setAnswer(found)
    })
    return () => {
      wanted = false
    }
  }, [rows])
  if (!answer)
    return (
      <div role="status" aria-label="Loading" className="flex flex-col gap-3">
        {Array.from({ length: 8 }).map((_, index) => (
          <Skeleton key={index} className="h-4 w-full" />
        ))}
      </div>
    )
  if (!answer.value)
    return <Quiet>Its rows could not be read. {answer.error}</Quiet>
  const names = new Map(file.columns.map((column) => [column.name, column]))
  const columns = answer.value.columns.filter(({ name }) => names.has(name))
  const shown = answer.value.rows.map((row) =>
    Object.fromEntries(
      columns.map(({ name }) => {
        const value = row[name]
        return [
          name,
          typeof value === 'string' && names.get(name)?.type === 'date'
            ? dateWords(value)
            : (value ?? null),
        ]
      }),
    ),
  )
  return (
    <section aria-label="The first rows" className="flex flex-col gap-2.5">
      <RowsGrid
        label={`The first rows of ${file.table}`}
        columns={columns}
        rows={shown}
        hidden={null}
      />
      <Quiet>
        {shown.length < all
          ? `${shown.length} of ${counted(all, 'row')}.`
          : `All ${counted(all, 'row')}.`}
      </Quiet>
    </section>
  )
}

function Kinds({
  env,
  title,
  sql,
  name,
  value,
}: {
  env: Env
  title: string
  sql: string
  name: string
  value: string
}) {
  const answer = useAnswer(env, sql)
  // The rows are there either way; a query engine that is busy is no trouble here.
  if (answer?.error) return null
  return (
    <section className="flex flex-col gap-3">
      <Heading level={3}>{title}</Heading>
      {answer?.result ? (
        <Bars
          label={title}
          rows={answer.result.rows}
          name={name}
          value={value}
        />
      ) : (
        <Skeleton className="h-24 w-full" />
      )}
    </section>
  )
}

function Remove({ env, file }: { env: Env; file: FileTable }) {
  const navigate = useNavigate()
  const router = useRouter()
  const [open, setOpen] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const undo = async () => {
    setBusy(true)
    setError(null)
    try {
      await takeTableBack({ data: { env, table: file.table } })
      forgetRecent(env, file.asset_id)
      await navigate({ to: '/', search: { env } })
      // Home shows what the menu around every page has read.
      await router.invalidate()
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        Remove this table
      </Button>
      <Dialog
        open={open}
        onOpenChange={(next) => (busy ? null : setOpen(next))}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove {file.table}?</DialogTitle>
          </DialogHeader>
          <DialogBody className="flex flex-col gap-3 text-[13px] leading-normal">
            <p className="m-0">
              The table goes with every row in it, its checks and its schedule.
              Anyone who asks for it no longer finds it.
            </p>
            <p className="m-0">
              Your {counted(file.files.length, 'file')}{' '}
              {file.files.length === 1 ? 'stays' : 'stay'} in the project, under{' '}
              <code>inbox/taken-back</code>.
            </p>
            <Notice tone="bad">{error}</Notice>
          </DialogBody>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setOpen(false)}
            >
              Keep it
            </Button>
            <Button
              variant="destructive"
              disabled={busy}
              onClick={() => void undo()}
            >
              {busy ? 'Removing it…' : 'Remove it'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

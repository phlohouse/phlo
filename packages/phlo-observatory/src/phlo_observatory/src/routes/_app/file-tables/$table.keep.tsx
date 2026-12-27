/** Where new rows come from: a folder phlo looks in, another source, or someone's own files. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import {
  addTableFile,
  getFileTable,
  practiseFixing,
  saveFileTableExpectation,
  saveFileTableSchedule,
} from '@/lib/data/api/file-tables'
import { getAlerts, getHostJobs } from '@/lib/data/api/host'
import {
  isNextRun,
  scheduleWords,
  schedules,
  things,
  waitWords,
  waits,
} from '@/lib/file-tables'
import { useRefresh } from '@/lib/use-refresh'
import { atHour, clock, moment, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { counted, errorWords, sentence } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import {
  Beside,
  InOrder,
  NextCard,
  Quiet,
  StepOf,
  WithNext,
} from '@/components/file-tables/path'
import { PickFile } from '@/components/file-tables/pick-file'
import { FilesLate } from '@/components/file-tables/late'
import { AlertsSetting } from '@/components/host/alerts'
import { useLoad } from '@/components/file-tables/use-load'
import { NoFileTable } from '@/components/file-tables/no-table'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { RadioDot, RadioGroup } from '@/components/ui/checkbox'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { Labelled } from '@/components/ui/field'
import type { FileTable, FileTablePage } from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/keep')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params: { table }, deps: { env } }) => {
    const [page, alerts, jobs] = await Promise.all([
      getFileTable({ data: { env, table } }),
      getAlerts({ data: { env } }),
      getHostJobs({ data: { env } }),
    ])
    return { env, page, alerts, helperRuns: jobs?.helper.running ?? false }
  },
  head: ({ params }) => ({
    meta: [{ title: `Keep ${params.table} up to date · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: NoFileTable,
  component: KeepPage,
})

type Way = 'folder' | 'source' | 'myself'

const ways: Array<{ value: Way; title: string; says: string }> = [
  {
    value: 'folder',
    title: 'A folder',
    says: 'Someone, or another program, saves a new file there.',
  },
  {
    value: 'source',
    title: 'Straight from the source',
    says: 'phlo reads the database or the app itself.',
  },
  {
    value: 'myself',
    title: 'I’ll bring them',
    says: 'Upload a file when you have one.',
  },
]

function KeepPage() {
  const { env, page, alerts, helperRuns } = Route.useLoaderData()
  const { file } = page
  const words = things(file.table)
  const [way, setWay] = React.useState<Way>('folder')
  const checks = file.checks.length
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Tables', to: '/assets' },
          { label: file.table, to: `/file-tables/${file.table}` },
        ]}
        title="Keep it up to date"
        actions={<StepOf step={4} />}
      />
      <WithNext
        next={
          <>
            {way === 'folder' ? <Folder env={env} page={page} /> : null}
            {way === 'myself' ? <Myself env={env} file={file} /> : null}
            {way === 'source' ? (
              <NextCard title="Connect it">
                <Quiet className="text-[13px]">
                  A source makes a table of its own. When it has what you need,
                  you can take this one back.
                </Quiet>
                <Link
                  to="/sources"
                  search={{ env, tab: 'add' }}
                  className={buttonVariants()}
                >
                  See the sources
                </Link>
              </NextCard>
            ) : null}
            <Practise env={env} file={file} />
          </>
        }
      >
        <PageTitle title={`Where will new ${words.many} come from?`}>
          phlo fetches them,{' '}
          {checks ? `runs your ${counted(checks, 'check')}` : 'reads them'},
          then adds them to the table.
        </PageTitle>
        <RadioGroup
          aria-label={`Where new ${words.many} come from`}
          value={way}
          onValueChange={(value) => setWay(value as Way)}
          className="grid gap-3 @min-[40rem]/page:grid-cols-3"
        >
          {ways.map(({ value, title, says }) => (
            <label
              key={value}
              htmlFor={`way-${value}`}
              className={cn(
                'flex cursor-pointer gap-2.5 rounded-xl border p-3.5 text-[13px]',
                way === value
                  ? 'border-primary bg-info-soft'
                  : 'border-border-card hover:border-border-strong',
              )}
            >
              <RadioDot id={`way-${value}`} value={value} className="mt-0.5" />
              <span className="min-w-0">
                <span className="font-medium">{title}</span>
                <span className="block text-[12.5px] leading-snug text-text-3">
                  {says}
                </span>
              </span>
            </label>
          ))}
        </RadioGroup>
        {way === 'folder' ? (
          <Panel className="flex flex-col gap-2 p-4 text-[13px]">
            <Heading level={3}>Folder</Heading>
            <code className="rounded-lg bg-sunken px-3 py-2 font-mono text-[12.5px]">
              {file.folder}
            </code>
            <Quiet>
              Inside your project, on the computer that runs phlo. It has{' '}
              {counted(file.files.length, 'file')} in it now. Each new file
              needs the same columns, and phlo reads all of them each time, so a
              corrected file corrects the table.
            </Quiet>
          </Panel>
        ) : null}
        <section className="flex flex-col gap-2 text-[13px]">
          <Heading level={3}>If something goes wrong</Heading>
          <p className="m-0 leading-normal text-text-2">
            {sentence(words.many)} that break a check never get in. You see it
            on Home and beside Runs in the menu, with the row that did it.
          </p>
          <AlertsSetting env={env} alerts={alerts} helperRuns={helperRuns} />
          <Expected env={env} file={file} alerted={alerts?.on ?? null} />
        </section>
      </WithNext>
    </>
  )
}

/** How long without a new file is too long. */
function Expected({
  env,
  file,
  alerted,
}: {
  env: Env
  file: FileTable
  /** Whether alerts are on, or null for someone who may not know. */
  alerted: boolean | null
}) {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const { many } = things(file.table)
  const hours = file.expect_within_hours
  const save = async (value: string) => {
    setBusy(true)
    setError(null)
    try {
      await saveFileTableExpectation({
        data: { env, table: file.table, hours: Number(value) || null },
      })
      await router.invalidate()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-col gap-2 pt-2">
      <Labelled
        label={`Say so when no new ${many} arrive for`}
        className="max-w-sm"
      >
        <Select
          aria-label={`Say so when no new ${many} arrive for`}
          value={String(hours ?? 0)}
          disabled={busy}
          onValueChange={(value) => void save(value)}
          options={[
            { value: '0', label: 'It does not matter' },
            ...waits(hours).map((value) => ({
              value: String(value),
              label: waitWords(value),
            })),
          ]}
        />
      </Labelled>
      {file.files_late ? <FilesLate file={file} /> : null}
      {hours && alerted === false ? (
        <Quiet>
          You see it on this table’s pages. Turn alerts on to hear about it.
        </Quiet>
      ) : null}
      <Notice tone="bad">{error}</Notice>
    </div>
  )
}

/** The hour of a schedule for the reader: schedules go by the project's time zone. */
function local(cron: string, zone: string, projectZone: string) {
  const hour = /^0 (\d+) /.exec(cron)?.[1]
  if (!hour) return null
  const at = atHour(Number(hour), projectZone)
  const here = clock(at, zone)
  return here === clock(at, projectZone) ? null : here
}

/** When phlo looks in the folder next, and what to call once another schedule is saved. */
function useNextLook({ file, about }: FileTablePage, projectZone: string) {
  const at = about?.next_at
  // The orchestrator takes a moment to go by a schedule that was only just saved.
  const next =
    at &&
    file.schedule &&
    isNextRun(file.schedule, at, about.observed_at, projectZone)
      ? { at, now: about.observed_at }
      : null
  const [saved, setSaved] = React.useState(0)
  useRefresh(3, saved > 0 && next === null)
  React.useEffect(() => {
    if (!saved) return
    const timer = window.setTimeout(() => setSaved(0), 60_000)
    return () => window.clearTimeout(timer)
  }, [saved])
  return { next, onSaved: () => setSaved((times) => times + 1) }
}

function Folder({ env, page }: { env: Env; page: FileTablePage }) {
  const { file } = page
  const router = useRouter()
  const zone = useTimeZone()
  const { projectZone } = Route.useRouteContext()
  const [schedule, setSchedule] = React.useState(
    file.schedule ?? schedules[0]?.value ?? '',
  )
  const { next, onSaved } = useNextLook(page, projectZone)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const { many } = things(file.table)
  const save = async (value: string | null) => {
    setBusy(true)
    setError(null)
    try {
      await saveFileTableSchedule({
        data: { env, table: file.table, schedule: value },
      })
      onSaved()
      await router.invalidate()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  const here = local(schedule, zone, projectZone)
  const isOn = file.schedule !== null
  const changed = file.schedule !== schedule
  const known = schedules.some((item) => item.value === schedule)
  return (
    <NextCard title={isOn ? 'It is turned on' : 'What will happen'}>
      <Labelled label="Look for new files">
        <Select
          aria-label="Look for new files"
          value={schedule}
          disabled={busy}
          onValueChange={(picked) => setSchedule(picked)}
          options={[
            ...(known
              ? []
              : [{ value: schedule, label: scheduleWords(schedule) }]),
            ...schedules.map(({ value, label }) => ({
              value: value,
              label: label,
            })),
          ]}
        />
      </Labelled>
      {here ? (
        <Quiet>
          That is {projectZone} time. Where you are it is {here}.
        </Quiet>
      ) : null}
      {isOn && !changed ? (
        <>
          <Said tone="info">
            {next
              ? `phlo looks in ${file.folder} next at ${moment(next.at, zone, next.now)}.`
              : `phlo looks in ${file.folder} at the next time you chose.`}
          </Said>
          <Link
            to="/assets/$assetId"
            params={{ assetId: file.asset_id }}
            search={{ env }}
            className={buttonVariants()}
          >
            Open the table
          </Link>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => void save(null)}
          >
            {busy ? 'Turning it off…' : 'Turn it off'}
          </Button>
        </>
      ) : (
        <>
          <InOrder
            items={[
              { title: `Look in ${file.folder}` },
              {
                title: file.checks.length
                  ? `Check all the ${many}`
                  : `Read all the ${many}`,
              },
              { title: 'Update the table, if nothing is wrong' },
            ]}
          />
          <Button disabled={busy} onClick={() => void save(schedule)}>
            {busy ? 'Saving…' : isOn ? 'Change it' : 'Turn it on'}
          </Button>
          <Quiet>You can change this or turn it off here.</Quiet>
        </>
      )}
      <Notice tone="bad">{error}</Notice>
    </NextCard>
  )
}

function Myself({ env, file }: { env: Env; file: FileTable }) {
  const { doing, error, setError, load } = useLoad(env, file.table)
  const { many } = things(file.table)
  return (
    <NextCard title={`Add more ${many}`}>
      <Quiet className="text-[13px]">
        Choose a CSV with the same columns. phlo checks it and loads it right
        away.
      </Quiet>
      <PickFile
        disabled={doing !== null}
        onProblem={setError}
        onPick={(chosen) => {
          const data = new FormData()
          data.set('env', env)
          data.set('table', file.table)
          data.set('file', chosen)
          void load(() => addTableFile({ data }))
        }}
      >
        {doing === 'change'
          ? 'Adding it…'
          : doing
            ? 'Starting the load…'
            : 'Choose a file'}
      </PickFile>
      <Notice tone="bad">{error}</Notice>
    </NextCard>
  )
}

function Practise({ env, file }: { env: Env; file: FileTable }) {
  const { doing, error, load } = useLoad(env, file.table)
  if (file.problem_count)
    return (
      <Beside title="A file is wrong right now">
        <Quiet>phlo stops before saving, until it is fixed.</Quiet>
        <Link
          to="/file-tables/$table/fix"
          params={{ table: file.table }}
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          See the row and fix it
        </Link>
      </Beside>
    )
  return (
    <Beside title="One day a file will be wrong">
      <Quiet>
        It happens to everyone. phlo stops, shows you the row, and helps you fix
        it.
      </Quiet>
      {file.can_practise ? (
        <>
          <Button
            variant="outline"
            disabled={doing !== null}
            onClick={() =>
              void load(() =>
                practiseFixing({ data: { env, table: file.table } }),
              )
            }
          >
            {doing ? 'A new file is arriving…' : 'Practise fixing one now'}
          </Button>
          <Notice tone="bad">{error}</Notice>
        </>
      ) : null}
    </Beside>
  )
}

/** Where new rows come from: a folder phlo looks in, another source, or someone's own files. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import {
  addTableFile,
  getFileTable,
  practiseFixing,
  saveFileTableSchedule,
} from '@/lib/data/api/file-tables'
import { scheduleWords, schedules, things } from '@/lib/file-tables'
import { clock, moment, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { counted, sentence } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import {
  Beside,
  InOrder,
  NextCard,
  Problem,
  Quiet,
  StepOf,
  WithNext,
  errorWords,
} from '@/components/file-tables/path'
import { PickFile } from '@/components/file-tables/pick-file'
import { useLoad } from '@/components/file-tables/use-load'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { RadioDot, RadioGroup } from '@/components/ui/checkbox'
import type { FileTable, FileTablePage } from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/keep')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params: { table }, deps: { env } }) => ({
    env,
    page: await getFileTable({ data: { env, table } }),
  }),
  head: ({ params }) => ({
    meta: [{ title: `Keep ${params.table} up to date · phlo` }],
  }),
  pendingComponent: PageSkeleton,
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
  const { env, page } = Route.useLoaderData()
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
          className="grid gap-3 sm:grid-cols-3"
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
            <h3 className="m-0 font-medium">Folder</h3>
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
          <h3 className="m-0 text-sm font-medium">If something goes wrong</h3>
          <p className="m-0 max-w-[80ch] leading-normal text-text-2">
            {sentence(words.many)} that break a check never get in. You see it
            on Home and beside Runs in the menu, with the row that did it. To
            hear about it by email or in a chat, add{' '}
            <code className="font-mono text-[12.5px]">alerts</code> to{' '}
            <code className="font-mono text-[12.5px]">phlo.yaml</code>.
          </p>
        </section>
      </WithNext>
    </>
  )
}

/** The hour of a schedule for the reader: schedules run by UTC. */
function local(cron: string, zone: string) {
  const hour = /^0 (\d+) /.exec(cron)?.[1]
  if (!hour) return null
  const at = new Date()
  at.setUTCHours(Number(hour), 0, 0, 0)
  const here = clock(at.getTime(), zone)
  return here === clock(at.getTime(), 'UTC') ? null : here
}

function Folder({
  env,
  page: { file, about },
}: {
  env: Env
  page: FileTablePage
}) {
  const router = useRouter()
  const zone = useTimeZone()
  const [schedule, setSchedule] = React.useState(
    file.schedule ?? schedules[0]?.value ?? '',
  )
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
      await router.invalidate()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  const here = local(schedule, zone)
  const isOn = file.schedule !== null
  const changed = file.schedule !== schedule
  const known = schedules.some((item) => item.value === schedule)
  return (
    <NextCard title={isOn ? 'It is turned on' : 'What will happen'}>
      <label className="flex flex-col gap-1.5">
        <span>Look for new files</span>
        <select
          value={schedule}
          disabled={busy}
          onChange={(event) => setSchedule(event.target.value)}
          className="h-9 rounded-lg border border-input bg-card px-2.5 text-[13px] focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-primary-soft focus-visible:outline-none"
        >
          {known ? null : (
            <option value={schedule}>{scheduleWords(schedule)}</option>
          )}
          {schedules.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {here ? <Quiet>That is UTC. Where you are it is {here}.</Quiet> : null}
      {isOn && !changed ? (
        <>
          <p role="status" className="m-0 leading-normal text-text-2">
            {about?.next_at
              ? `phlo looks in ${file.folder} next at ${moment(about.next_at, zone, about.observed_at)}.`
              : `phlo looks in ${file.folder} at the next time you chose.`}
          </p>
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
      <Problem>{error}</Problem>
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
      <Problem>{error}</Problem>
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
          <Problem>{error}</Problem>
        </>
      ) : null}
    </Beside>
  )
}

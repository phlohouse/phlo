/** What should always be true about a table: rules phlo suggests, and ones someone writes. */
import * as React from 'react'
import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { CheckIcon, PlusIcon, TriangleAlertIcon } from 'lucide-react'
import { getFileTable, saveFileTableChecks } from '@/lib/data/api/file-tables'
import { checkEvidence, checkKey, checkWords, things } from '@/lib/file-tables'
import { are, counted, errorWords, number } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import { AddCheck } from '@/components/file-tables/add-check'
import {
  Beside,
  InOrder,
  NextCard,
  Quiet,
  StepOf,
  WithNext,
} from '@/components/file-tables/path'
import { NoFileTable } from '@/components/file-tables/no-table'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/checkbox'
import { Notice } from '@/components/ui/notice'
import type { FileTable, TableCheck } from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/checks')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params: { table }, deps: { env } }) => ({
    env,
    file: (await getFileTable({ data: { env, table } })).file,
  }),
  head: ({ params }) => ({
    meta: [{ title: `Checks on ${params.table} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: NoFileTable,
  component: ChecksPage,
})

const plain = ({ column, rule, value }: TableCheck): TableCheck => ({
  column,
  rule,
  value,
})

/** The rows that a check stops now, among those phlo names. */
const broken = (file: FileTable | null, check: TableCheck) =>
  file?.problems.filter(
    (problem) => problem.column === check.column && problem.rule === check.rule,
  ) ?? []

function ChecksPage() {
  const { env, file } = Route.useLoaderData()
  return <Checks key={file.table} env={env} file={file} />
}

/** Ask what the choices would do, a moment after the last one was made. */
function useTried(env: Env, file: FileTable, checks: Array<TableCheck>) {
  const asked = JSON.stringify(checks)
  const [tried, setTried] = React.useState<{
    asked: string
    file: FileTable
  } | null>(null)
  React.useEffect(() => {
    let wanted = true
    const timer = setTimeout(() => {
      void saveFileTableChecks({
        data: {
          env,
          table: file.table,
          checks: JSON.parse(asked),
          try_it: true,
        },
      }).then(
        (answer) => {
          if (wanted) setTried({ asked, file: answer })
        },
        // Keeping them says what is wrong.
        () => undefined,
      )
    }, 250)
    return () => {
      wanted = false
      clearTimeout(timer)
    }
  }, [env, file.table, asked])
  return tried?.asked === asked ? tried.file : null
}

function Checks({ env, file }: { env: Env; file: FileTable }) {
  const navigate = useNavigate()
  const words = things(file.table)
  const [all, setAll] = React.useState<Array<TableCheck>>(() => {
    const known = new Set(file.checks.map(checkKey))
    return [
      ...file.checks,
      ...file.suggested.filter((item) => !known.has(checkKey(item))).map(plain),
    ]
  })
  const [on, setOn] = React.useState(
    () =>
      new Set(
        (file.checks.length
          ? file.checks
          : file.suggested.filter((item) => item.worth_it)
        ).map(checkKey),
      ),
  )
  const [adding, setAdding] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const chosen = all.filter((check) => on.has(checkKey(check)))
  const tried = useTried(env, file, chosen)
  const suggested = new Map(
    file.suggested.map((item) => [checkKey(item), item]),
  )
  const keep = async () => {
    setBusy(true)
    setError(null)
    try {
      await saveFileTableChecks({
        data: { env, table: file.table, checks: chosen, try_it: false },
      })
      await navigate({
        to: '/file-tables/$table/ask',
        params: { table: file.table },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  const stops = tried?.bad_row_count ?? 0
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Tables', to: '/assets' },
          { label: file.table, to: `/file-tables/${file.table}` },
        ]}
        title="Checks"
        actions={<StepOf step={2} />}
      />
      <WithNext
        next={
          <>
            <NextCard title={`${counted(chosen.length, 'check')} turned on`}>
              <Quiet className="text-[13px]">
                {chosen.length
                  ? `They run each time new ${words.many} arrive. You can change them whenever you like.`
                  : `Without any, phlo loads whatever the files say.`}
              </Quiet>
              <Button disabled={busy} onClick={() => void keep()}>
                {busy
                  ? 'Keeping them…'
                  : chosen.length
                    ? `Keep ${are(chosen.length, 'this check', `these ${chosen.length} checks`)}`
                    : 'Go on without checks'}
              </Button>
              {stops ? (
                <Quiet className="text-warn-ink">
                  {counted(stops, words.one, words.many)}{' '}
                  {are(stops, 'breaks', 'break')} one of them now, so the next
                  load would stop.
                </Quiet>
              ) : null}
              <Notice tone="bad">{error}</Notice>
            </NextCard>
            <Beside title="When one fails">
              <InOrder
                items={[
                  { title: 'phlo stops before saving anything' },
                  { title: `Your table keeps the last good ${words.many}` },
                  { title: 'You’re shown the exact row' },
                ]}
              />
              {file.can_practise ? (
                <Quiet>You can practise that in step 4.</Quiet>
              ) : null}
            </Beside>
            {tried ? <Written before={file} after={tried} /> : null}
          </>
        }
      >
        <PageTitle title={`What should always be true about ${file.table}?`}>
          {file.suggested.length
            ? `phlo looked at your ${counted(file.row_count, words.one, words.many)} and suggests these. Turn on the ones that matter.`
            : 'Say what must be true of every row. phlo checks it before each load.'}
        </PageTitle>
        <Panel className="divide-y divide-line">
          {all.map((check) => {
            const key = checkKey(check)
            const idea = suggested.get(key)
            const says = checkWords(check, words)
            const wrong = on.has(key) ? broken(tried ?? file, check) : []
            const same =
              idea && JSON.stringify(idea.value) === JSON.stringify(check.value)
            return (
              <div key={key} className="flex items-start gap-3.5 px-4 py-3.5">
                <Switch
                  aria-label={says}
                  checked={on.has(key)}
                  className="mt-0.5"
                  onCheckedChange={(next) => {
                    const after = new Set(on)
                    if (next) after.add(key)
                    else after.delete(key)
                    setOn(after)
                  }}
                />
                <div className="min-w-0 flex-1 text-[13px]">
                  <div className="[overflow-wrap:anywhere]">{says}</div>
                  <Quiet>
                    {wrong[0]
                      ? `${wrong[0].file}, row ${number(wrong[0].row ?? 0)}: ${wrong[0].message}`
                      : same
                        ? checkEvidence(idea, file.row_count, words)
                        : 'You wrote this one.'}
                  </Quiet>
                </div>
                {wrong.length ? (
                  <Mark
                    good={false}
                    says={
                      tried && tried.problem_count > tried.problems.length
                        ? 'Many rows break it'
                        : `${counted(wrong.length, 'row')} ${are(wrong.length, 'breaks', 'break')} it`
                    }
                  />
                ) : same || (on.has(key) && tried) ? (
                  <Mark good says="True today" />
                ) : null}
              </div>
            )
          })}
          {all.length ? null : (
            <p className="m-0 p-4 text-[13px] text-text-3">
              phlo has no suggestions for these rows. Write your own.
            </p>
          )}
        </Panel>
        {adding ? (
          <AddCheck
            columns={file.columns}
            words={words}
            onCancel={() => setAdding(false)}
            onAdd={(check) => {
              const key = checkKey(check)
              setAll((known) =>
                known.some((item) => checkKey(item) === key)
                  ? known.map((item) => (checkKey(item) === key ? check : item))
                  : [...known, check],
              )
              setOn((known) => new Set(known).add(key))
              setAdding(false)
            }}
          />
        ) : (
          <Button
            variant="outline"
            className="self-start"
            onClick={() => setAdding(true)}
          >
            <PlusIcon /> Write your own
          </Button>
        )}
        <p className="m-0 text-[13px]">
          <Link
            to="/file-tables/$table/ask"
            params={{ table: file.table }}
            search={{ env }}
          >
            Skip this for now
          </Link>
        </p>
      </WithNext>
    </>
  )
}

function Mark({ good, says }: { good: boolean; says: string }) {
  return (
    <span
      className={
        good
          ? 'flex shrink-0 items-center gap-1.5 text-[12.5px] text-ok-text'
          : 'flex shrink-0 items-center gap-1.5 text-[12.5px] text-warn-ink'
      }
    >
      {good ? (
        <CheckIcon className="size-3.5" aria-hidden />
      ) : (
        <TriangleAlertIcon className="size-3.5" aria-hidden />
      )}
      {says}
    </span>
  )
}

/** The lines that the choices add to the table's file, or take from it. */
function Written({ before, after }: { before: FileTable; after: FileTable }) {
  const lines = after.description.split('\n')
  const old = before.description.split('\n')
  const changed = lines.flatMap((line, index) => {
    if (!line.trim()) return []
    const isRule = /^\s+(required|unique|minimum|maximum|one_of):/.test(line)
    if (!isRule) return []
    const column = lines
      .slice(0, index)
      .findLast((item) => /^\s*- name:/.test(item))
    return [{ line: line.trim(), name: column?.split(':')[1]?.trim() ?? '' }]
  })
  return (
    <Beside title="What gets written">
      <pre className="m-0 w-full overflow-x-auto rounded-lg bg-sunken p-3 font-mono text-[12px] leading-relaxed">
        {after.written[0]}
        {'\n'}
        {changed.map(({ line, name }) => (
          <span key={`${name}${line}`} className="block text-ok-text">
            + {name}: {line}
          </span>
        ))}
        {changed.length ? null : (
          <span className="block text-muted-foreground">No checks</span>
        )}
      </pre>
      {old.length !== lines.length ? (
        <Quiet>
          It is a small file in your project. You can edit it there too.
        </Quiet>
      ) : null}
    </Beside>
  )
}

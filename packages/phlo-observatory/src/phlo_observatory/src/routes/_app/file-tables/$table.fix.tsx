/** A row that stopped a load: which one, what is wrong with it, and the ways out. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { CheckIcon, CopyIcon } from 'lucide-react'
import {
  addTableFile,
  getFileTable,
  saveFileTableChecks,
  setRowsAside,
} from '@/lib/data/api/file-tables'
import { getTableMap } from '@/lib/data/api/tables'
import {
  badRows,
  checkWords,
  dateWords,
  problemMessage,
  problemSummary,
  readDate,
  things,
} from '@/lib/file-tables'
import { moment, useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { are, counted, number, sentence } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import {
  Beside,
  InOrder,
  Problem,
  Quiet,
  WithNext,
} from '@/components/file-tables/path'
import { PickFile } from '@/components/file-tables/pick-file'
import { useLoad } from '@/components/file-tables/use-load'
import { later } from '@/components/assets/overview'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import type {
  FileTable,
  FileTablePage,
  RowProblem,
  TableCheck,
} from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/fix')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params: { table }, deps: { env } }) => {
    const page = await getFileTable({ data: { env, table } })
    const map = await later(
      getTableMap({ data: { env, table: page.file.asset_id, back: 1 } }),
    )
    return { env, page, depends: map.value?.depends ?? null }
  },
  head: ({ params }) => ({ meta: [{ title: `Fix ${params.table} · phlo` }] }),
  pendingComponent: PageSkeleton,
  component: FixPage,
})

function FixPage() {
  const { env, page, depends } = Route.useLoaderData()
  const { file, about } = page
  const failed = about?.runs.find((run) => run.state === 'failed')
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Tables', to: '/assets' },
          { label: file.table, to: `/file-tables/${file.table}` },
        ]}
        title="What stopped it"
        actions={
          failed ? (
            <Link
              to="/runs/$runId"
              params={{ runId: failed.run_id }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              See every step
            </Link>
          ) : undefined
        }
      />
      {file.problem_count ? (
        file.problems[0] ? (
          <Fix
            env={env}
            page={page}
            first={file.problems[0]}
            depends={depends}
          />
        ) : (
          <EmptyState className="m-6" title="Something in the files is wrong">
            Someone who may change this project can see the row and fix it.
          </EmptyState>
        )
      ) : (
        <Nothing env={env} page={page} />
      )}
    </>
  )
}

/** The files are right, so all that is left is to load them. */
function Nothing({
  env,
  page: { file, about },
}: {
  env: Env
  page: FileTablePage
}) {
  const { doing, error, load } = useLoad(env, file.table)
  const behind = about?.table.state === 'stopped'
  const empty = !file.row_count
  return (
    <div className="flex flex-col items-start gap-4 px-4 py-6 lg:px-8">
      <PageTitle
        title={
          empty
            ? `There are no ${things(file.table).many} in ${file.folder}`
            : 'Nothing is wrong with the files now'
        }
      >
        {empty
          ? 'Put a file with some in the folder, then load it. The table still shows what it had before.'
          : behind
            ? 'The table still shows what it had before. Load it to bring it up to date.'
            : 'Every row passes its checks.'}
      </PageTitle>
      <div className="flex gap-2">
        {behind && !empty ? (
          <Button disabled={doing !== null} onClick={() => void load()}>
            {doing ? 'Starting the load…' : 'Load it'}
          </Button>
        ) : null}
        <Link
          to="/assets/$assetId"
          params={{ assetId: file.asset_id }}
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          Open the table
        </Link>
      </div>
      <Problem>{error}</Problem>
    </div>
  )
}

const ruleOf = (problem: RowProblem): TableCheck['rule'] | null =>
  problem.rule === 'file' ||
  problem.rule === 'column' ||
  problem.rule === 'type'
    ? null
    : problem.rule

/** The checks that the rows break; empty when turning checks off would not help. */
function checksInTheWay(file: FileTable) {
  const rules = file.problems.map((problem) => ({
    column: problem.column,
    rule: ruleOf(problem),
  }))
  if (rules.some((item) => item.rule === null)) return []
  return file.checks.filter((check) =>
    rules.some(
      (item) => item.column === check.column && item.rule === check.rule,
    ),
  )
}

function WhatHappened({
  page: { file, about },
  first,
  had,
}: {
  page: FileTablePage
  first: RowProblem
  had: number | null
}) {
  const zone = useTimeZone()
  const { one, many } = things(file.table)
  const source = file.files.find((item) => item.name === first.file)
  const inFile = source?.rows ?? 0
  const inTheWay = checksInTheWay(file)
  const broken = file.bad_row_count
  return (
    <Beside title="What happened">
      <InOrder
        items={[
          {
            title: 'A new file arrived',
            more: source
              ? `${first.file}, ${moment(source.modified_at, zone, about?.observed_at ?? source.modified_at)}`
              : first.file,
            mark: 'ok',
          },
          ...(inFile
            ? [
                {
                  title: `phlo read ${counted(inFile, one, many)}`,
                  mark: 'ok' as const,
                },
              ]
            : []),
          {
            title: inTheWay.length
              ? `${broken === 1 ? 'One' : number(broken)} broke a check`
              : 'It could not be read as it is',
            more: inTheWay[0]
              ? checkWords(inTheWay[0], { one, many })
              : first.message,
            mark: 'bad',
          },
          {
            title: 'Nothing was saved',
            more:
              had === null
                ? 'The table is as it was'
                : `The ${counted(had, one, many)} from before are safe`,
          },
        ]}
      />
    </Beside>
  )
}

/** The rows themselves, with what is wrong in them. */
function Stopped({ file, first }: { file: FileTable; first: RowProblem }) {
  const { one, many } = things(file.table)
  const bad = badRows(file.problems)
  const broken = file.bad_row_count
  const files = new Set(bad.map((row) => row.file))
  return bad.length ? (
    <Panel className="flex min-w-0 flex-col gap-2 p-4">
      <h3 className="m-0 text-sm font-medium">
        {broken === 1
          ? `The ${one} that stopped it`
          : bad.length < broken
            ? `The first ${bad.length} of ${number(broken)} ${many} that stopped it`
            : `The ${number(broken)} ${many} that stopped it`}
      </h3>
      <BadRows file={file} rows={bad} many={files.size > 1} />
      {bad.slice(0, 3).map((row) => (
        <Quiet key={`${row.file}:${row.row}`}>
          {row.file}, row {number(row.row)}:{' '}
          {Object.values(row.wrong).join(' ')}
        </Quiet>
      ))}
    </Panel>
  ) : (
    <Problem>
      {first.file}: {first.message}
    </Problem>
  )
}

/** "Load the other 22" */
const othersWords = (good: number | null) => {
  if (good === null) return 'Load the others'
  return `Load the other ${good === 1 ? 'one' : number(good)}`
}

function WaysOut({
  env,
  file,
  first,
}: {
  env: Env
  file: FileTable
  first: RowProblem
}) {
  const { one, many } = things(file.table)
  const { doing, error, setError, load } = useLoad(env, file.table)
  const bad = badRows(file.problems)
  const files = new Set(file.problems.map((problem) => problem.file))
  const inTheWay = checksInTheWay(file)
  const broken = file.bad_row_count
  // Rows can wait to one side only when all of the trouble is in rows.
  const canWait = broken > 0 && file.problems.every((item) => item.row !== null)
  const inFile = file.files.find((item) => item.name === first.file)?.rows ?? 0
  const goodInFile = Math.max(0, inFile - broken)
  const correct = (chosen: File) => {
    const data = new FormData()
    data.set('env', env)
    data.set('table', file.table)
    data.set('file', chosen)
    data.set('instead', first.file)
    return load(() => addTableFile({ data }))
  }
  const missing = first.rule === 'required' && inTheWay.length === 1
  return (
    <section className="flex flex-col gap-3">
      <h3 className="m-0 text-sm font-medium">Pick whichever is true</h3>
      <div className="grid gap-3 md:grid-cols-3">
        <Choice
          title={
            missing ? `The ${first.column} was missed out` : 'The file is wrong'
          }
          says={`Get the file corrected, then add it here. It takes the place of ${first.file}. This is the best fix.`}
        >
          <PickFile
            disabled={doing !== null}
            onProblem={setError}
            onPick={(chosen) => void correct(chosen)}
          >
            Add the corrected file
          </PickFile>
        </Choice>
        {canWait ? (
          <Choice
            title={`I need the new ${many} now`}
            says={`Load everything else. ${broken === 1 ? `This ${one} waits` : `These ${number(broken)} wait`} to one side until the file is corrected.`}
          >
            <Button
              variant="outline"
              disabled={doing !== null || !file.row_count}
              onClick={() =>
                void load(() =>
                  setRowsAside({
                    data: {
                      env,
                      table: file.table,
                      rows:
                        bad.length === broken
                          ? bad.map((row) => ({
                              file: row.file,
                              row: row.row,
                            }))
                          : null,
                    },
                  }),
                )
              }
            >
              {othersWords(files.size === 1 ? goodInFile : null)}
            </Button>
          </Choice>
        ) : null}
        {inTheWay.length ? (
          <Choice
            title={
              missing
                ? `Some ${many} have no ${first.column}`
                : `These ${many} are right`
            }
            says={`Then ${are(inTheWay.length, 'the check is', 'the checks are')} too strict. Turn ${are(inTheWay.length, 'it', 'them')} off and load everything.`}
          >
            <Button
              variant="outline"
              disabled={doing !== null}
              onClick={() =>
                void load(() =>
                  saveFileTableChecks({
                    data: {
                      env,
                      table: file.table,
                      checks: file.checks.filter(
                        (check) => !inTheWay.includes(check),
                      ),
                      try_it: false,
                    },
                  }),
                )
              }
            >
              {missing
                ? `Allow empty ${first.column}`
                : `Turn ${are(inTheWay.length, 'the check', 'the checks')} off`}
            </Button>
          </Choice>
        ) : null}
      </div>
      {doing ? (
        <p role="status" className="m-0 text-[13px] text-text-2">
          {doing === 'change' ? 'Saving that…' : 'Starting the load…'}
        </p>
      ) : null}
      <Problem>{error}</Problem>
    </section>
  )
}

function Fix({
  env,
  page,
  first,
  depends,
}: {
  env: Env
  page: FileTablePage
  first: RowProblem
  depends: number | null
}) {
  const { file, rows: inTable, about } = page
  const { one, many } = things(file.table)
  const [check] = checksInTheWay(file)
  const had = about?.table.updated_at ? inTable : null
  return (
    <WithNext
      next={
        <>
          <WhatHappened page={page} first={first} had={had} />
          <Beside title="Is anyone affected?">
            <Quiet className="text-[13px]">
              People see the {many} from before, without the new ones.
              {depends
                ? ` ${counted(depends, 'thing')} ${are(depends)} built from this table and ${are(depends, 'has', 'have')} the older ${many} too.`
                : depends === 0
                  ? ' Nothing else is built from this table.'
                  : ''}
            </Quiet>
          </Beside>
          <Beside title="Words on this page">
            <dl className="m-0 grid grid-cols-[52px_minmax(0,1fr)] gap-x-3 gap-y-2">
              <dt className="text-muted-foreground">Check</dt>
              <dd className="m-0">Something you said must always be true.</dd>
              <dt className="text-muted-foreground">Run</dt>
              <dd className="m-0">One go at loading a table.</dd>
            </dl>
          </Beside>
        </>
      }
    >
      <div className="flex flex-col items-start gap-2.5">
        <Badge variant="bad">Needs you</Badge>
        <PageTitle title={`New ${many} didn’t load: ${problemSummary(file)}`}>
          {check
            ? `You asked for this: ${checkWords(check, { one, many }).toLowerCase()}. `
            : ''}
          phlo stopped before saving, so{' '}
          {had === null
            ? 'your table is as it was.'
            : `your table still has the ${number(had)} from before.`}
        </PageTitle>
      </div>
      <Stopped file={file} first={first} />
      <WaysOut env={env} file={file} first={first} />
      <section className="flex flex-col gap-3">
        <h3 className="m-0 text-sm font-medium">
          Someone else makes the file?
        </h3>
        <Message text={problemMessage(file)} />
      </section>
    </WithNext>
  )
}

function Choice({
  title,
  says,
  children,
}: {
  title: string
  says: string
  children: React.ReactNode
}) {
  return (
    <Panel className="flex flex-col items-start gap-1.5 p-4">
      <h4 className="m-0 text-[13px] font-medium [overflow-wrap:anywhere]">
        {title}
      </h4>
      <p className="m-0 pb-1.5 text-[13px] leading-normal text-text-3 [overflow-wrap:anywhere]">
        {says}
      </p>
      <div className="mt-auto">{children}</div>
    </Panel>
  )
}

function BadRows({
  file,
  rows,
  many,
}: {
  file: FileTable
  rows: ReturnType<typeof badRows>
  /** The rows come from more than one file. */
  many: boolean
}) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="The rows with something wrong. Scroll sideways for all columns."
      className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-ring"
    >
      <table className="w-full min-w-max border-collapse text-[13px]">
        <thead>
          <tr>
            {many ? <Heading>File</Heading> : null}
            <Heading>Row</Heading>
            {file.columns.map((column) => (
              <Heading key={column.name}>{column.name}</Heading>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.file}:${row.row}`}>
              {many ? (
                <td className="h-[34px] pr-5 whitespace-nowrap">{row.file}</td>
              ) : null}
              <td className="h-[34px] pr-5 font-mono text-xs text-muted-foreground">
                {row.row}
              </td>
              {file.columns.map((column) => {
                const text = row.values[column.name] ?? ''
                const wrong = column.name in row.wrong
                return (
                  <td
                    key={column.name}
                    title={row.wrong[column.name]}
                    className="h-[34px] max-w-[260px] truncate pr-5 whitespace-nowrap"
                  >
                    <span
                      className={cn(
                        wrong &&
                          'rounded-md bg-bad-soft px-1.5 py-0.5 font-medium text-bad-text',
                        !wrong && !text && 'text-faint',
                      )}
                    >
                      {text
                        ? column.dates
                          ? readDate(text, column.dates)
                          : dateWords(text)
                        : 'Empty'}
                    </span>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const Heading = ({ children }: { children: React.ReactNode }) => (
  <th className="h-[30px] border-b border-line pr-5 text-left text-xs font-normal whitespace-nowrap text-muted-foreground">
    {children}
  </th>
)

function Message({ text }: { text: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl bg-sunken px-4 py-3 text-[13px]">
      <p className="m-0 min-w-[200px] flex-1 whitespace-pre-line leading-normal [overflow-wrap:anywhere]">
        “{sentence(text)}”
      </p>
      <Button
        variant="outline"
        onClick={() =>
          void navigator.clipboard.writeText(text).then(
            () => {
              setCopied(true)
              window.setTimeout(() => setCopied(false), 2000)
            },
            // The browser can refuse. The message can still be selected.
            () => undefined,
          )
        }
      >
        {copied ? <CheckIcon /> : <CopyIcon />}
        {copied ? 'Copied' : 'Copy this message'}
      </Button>
    </div>
  )
}

/** Questions that a new table can answer, with the answer and how it was worked out. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { getFileTable } from '@/lib/data/api/file-tables'
import { saveQuery } from '@/lib/data/api/query'
import { dateWords, questionsFor } from '@/lib/file-tables'
import { inSql } from '@/lib/table-facts'
import { errorWords } from '@/lib/words'
import { cn } from '@/lib/utils'
import { Panel } from '@/components/activity/panel'
import { Bars } from '@/components/ui/bars'
import { Beside, NextCard, Quiet, StepOf } from '@/components/file-tables/path'
import { AddToNotebook } from '@/components/notebooks/add-to-notebook'
import { useAnswer } from '@/components/query/use-answer'
import { NoFileTable } from '@/components/file-tables/no-table'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/separator'
import { Heading } from '@/components/ui/heading'
import { SideList, SidePanel } from '@/components/ui/side'
import { Notice, Said } from '@/components/ui/notice'
import { FactGrid } from '@/components/ui/facts'
import { Mono } from '@/components/phlo/status'
import type { Question } from '@/lib/file-tables'
import type { FileTable } from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/file-tables/$table/ask')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params: { table }, deps: { env } }) => ({
    env,
    ...(await getFileTable({ data: { env, table } })),
  }),
  head: ({ params }) => ({
    meta: [{ title: `Ask about ${params.table} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: NoFileTable,
  component: AskPage,
})

function AskPage() {
  const { env, file, relation, about } = Route.useLoaderData()
  const { workspaceFeatures } = getRouteApi('/_app').useLoaderData()
  const can = workspaceFeatures?.query !== false
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Tables', to: '/assets' },
          { label: file.table, to: `/file-tables/${file.table}` },
        ]}
        title={`Ask about ${file.table}`}
        actions={<StepOf step={3} />}
      />
      {relation && about?.table.updated_at && can ? (
        <Ask
          env={env}
          file={file}
          relation={relation}
          notebooks={workspaceFeatures?.notebooks !== false}
        />
      ) : (
        <EmptyState
          className="m-6"
          title={
            can
              ? 'There is nothing to ask yet'
              : 'Questions are turned off here'
          }
          action={
            <Link
              to={can ? '/file-tables/$table' : '/file-tables/$table/keep'}
              params={{ table: file.table }}
              search={{ env }}
            >
              {can ? 'See how the load is going' : 'Go to the last step'}
            </Link>
          }
        >
          {can
            ? 'The table has to load first.'
            : 'An administrator can turn the query page on in Settings.'}
        </EmptyState>
      )}
    </>
  )
}

function Ask({
  env,
  file,
  relation,
  notebooks,
}: {
  env: Env
  file: FileTable
  relation: string
  notebooks: boolean
}) {
  const questions = React.useMemo(
    () => questionsFor(file, relation),
    [file, relation],
  )
  const [id, setId] = React.useState(questions[0]?.id)
  const question = questions.find((item) => item.id === id) ?? questions[0]
  if (!question) return null
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
      <SideList name="questions" usual={250} className="p-3">
        <nav
          aria-label="Questions"
          className="flex flex-col items-start gap-1 text-[13px]"
        >
          <Heading level={2} className="px-2.5 pb-1.5">
            Try one of these
          </Heading>
          {questions.map((item) => (
            <Button
              variant="item"
              key={item.id}
              aria-pressed={item.id === question.id}
              onClick={() => setId(item.id)}
              className="leading-snug [overflow-wrap:anywhere]"
            >
              {item.ask}
            </Button>
          ))}
          <Link
            to="/query"
            search={{
              env,
              sql: `select *\nfrom ${inSql(relation)}\nlimit 100`,
            }}
            className={cn(
              buttonVariants({ variant: 'outline' }),
              'mt-2 ml-2.5',
            )}
          >
            Write your own
          </Link>
        </nav>
      </SideList>
      <Answered
        key={question.id}
        env={env}
        question={question}
        notebooks={notebooks}
      />
      <SidePanel name="answer" usual={330} aria-label="How it was worked out">
        <Beside title="How it was worked out">
          <pre className="m-0 w-full overflow-x-auto rounded-lg bg-sunken p-3 font-mono text-[12px] leading-relaxed">
            {question.sql}
          </pre>
          <Quiet>
            This is SQL, the language tables are asked in. Change a word and run
            it again. You can’t break anything: questions only read.
          </Quiet>
          <Link
            to="/query"
            search={{ env, sql: question.sql }}
            className={buttonVariants({ variant: 'outline' })}
          >
            Open it in the editor
          </Link>
        </Beside>
        {file.schedule ? null : (
          <NextCard title="Last step: keep it up to date">
            <Quiet className="text-[13px]">
              These answers stop at what you loaded. Tell phlo where new{' '}
              {file.table} come from.
            </Quiet>
            <Link
              to="/file-tables/$table/keep"
              params={{ table: file.table }}
              search={{ env }}
              className={buttonVariants()}
            >
              Keep it up to date
            </Link>
          </NextCard>
        )}
      </SidePanel>
    </div>
  )
}

type Asked = {
  env: Env
  question: Question
  /** Whether there are notebooks here to keep it in. */
  notebooks: boolean
}

function Answered({ env, question, notebooks }: Asked) {
  const answer = useAnswer(env, question.sql)
  const rows = answer?.result?.rows
  const said = rows ? question.says(rows) : null
  return (
    <section
      aria-label="The answer"
      aria-busy={!answer}
      className="flex min-w-0 flex-col gap-4 px-3 py-3 @two/page:flex-1 @two/page:overflow-y-auto @two/page:p-4 @two/page:*:shrink-0"
    >
      <div className="flex flex-col gap-1.5" aria-live="polite">
        <Quiet>{question.ask}</Quiet>
        {said ? (
          <>
            <Heading level={2} size="page">
              {said.title}
            </Heading>
            <p className="m-0 text-[13px] text-text-2">{said.more}</p>
          </>
        ) : answer ? null : (
          <>
            <Skeleton className="h-5 w-64" />
            <Skeleton className="h-4 w-80" />
          </>
        )}
      </div>
      {answer?.error ? (
        <Notice tone="bad">
          The lakehouse could not answer. {answer.error}
        </Notice>
      ) : null}
      {rows?.length ? (
        <Panel className="p-4 @two/page:p-5">
          {question.name ? (
            <Bars
              label={question.ask}
              rows={rows}
              name={question.name}
              value={question.value}
              strong
            />
          ) : (
            <FactGrid
              className="@min-[40rem]/page:grid-cols-3"
              items={Object.entries(rows[0] ?? {}).map(
                ([name, value]) =>
                  [
                    name,
                    <Mono>
                      {typeof value === 'string' && Number.isNaN(Number(value))
                        ? dateWords(value)
                        : Number(value).toLocaleString('en-GB', {
                            maximumFractionDigits: 2,
                          })}
                    </Mono>,
                  ] as const,
              )}
            />
          )}
        </Panel>
      ) : null}
      {rows ? (
        <KeepQuestion env={env} question={question} notebooks={notebooks} />
      ) : null}
    </section>
  )
}

function KeepQuestion({ env, question, notebooks }: Asked) {
  const [adding, setAdding] = React.useState(false)
  const [state, setState] = React.useState<'no' | 'saving' | 'saved'>('no')
  const [error, setError] = React.useState<string | null>(null)
  const save = async () => {
    setState('saving')
    setError(null)
    try {
      await saveQuery({
        data: {
          env,
          name: question.ask,
          sql: question.sql,
          idempotencyKey: crypto.randomUUID(),
        },
      })
      setState('saved')
    } catch (reason) {
      setError(errorWords(reason))
      setState('no')
    }
  }
  return (
    <div className="flex flex-col items-start gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {state === 'saved' ? (
          <Said tone="info">
            Saved. It is on the{' '}
            <Link to="/query" search={{ env }}>
              Query page
            </Link>
            , under its question.
          </Said>
        ) : (
          <Button
            variant="outline"
            disabled={state === 'saving'}
            onClick={() => void save()}
          >
            {state === 'saving' ? 'Saving…' : 'Save this question'}
          </Button>
        )}
        {notebooks ? (
          <Button variant="outline" onClick={() => setAdding(true)}>
            Add to a notebook
          </Button>
        ) : null}
      </div>
      <AddToNotebook
        env={env}
        query={adding ? { title: question.ask, sql: question.sql } : null}
        onClose={() => setAdding(false)}
      />
      <Notice tone="bad">{error}</Notice>
    </div>
  )
}

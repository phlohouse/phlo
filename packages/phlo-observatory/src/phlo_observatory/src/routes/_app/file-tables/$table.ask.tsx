/** Questions that a new table can answer, with the answer and how it was worked out. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { getFileTable } from '@/lib/data/api/file-tables'
import { saveQuery } from '@/lib/data/api/query'
import { dateWords, questionsFor } from '@/lib/file-tables'
import { inSql } from '@/lib/table-facts'
import { cn } from '@/lib/utils'
import { Panel } from '@/components/activity/panel'
import { Bars } from '@/components/file-tables/bars'
import {
  Beside,
  NextCard,
  Problem,
  Quiet,
  StepOf,
  errorWords,
} from '@/components/file-tables/path'
import { useAnswer } from '@/components/file-tables/use-answer'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/separator'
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
        <Ask env={env} file={file} relation={relation} />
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
}: {
  env: Env
  file: FileTable
  relation: string
}) {
  const questions = React.useMemo(
    () => questionsFor(file, relation),
    [file, relation],
  )
  const [id, setId] = React.useState(questions[0]?.id)
  const question = questions.find((item) => item.id === id) ?? questions[0]
  if (!question) return null
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:grid lg:grid-cols-[250px_minmax(0,1fr)_330px]">
      <nav
        aria-label="Questions"
        className="flex flex-col items-start gap-1 border-b border-line p-4 text-[13px] lg:border-r lg:border-b-0 lg:py-6"
      >
        <h2 className="m-0 px-2.5 pb-1.5 text-sm font-medium">
          Try one of these
        </h2>
        {questions.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={item.id === question.id}
            onClick={() => setId(item.id)}
            className={cn(
              'w-full cursor-pointer rounded-lg px-2.5 py-2 text-left leading-snug [overflow-wrap:anywhere] focus-visible:outline-2 focus-visible:outline-ring',
              item.id === question.id ? 'bg-nav-on' : 'hover:bg-soft',
            )}
          >
            {item.ask}
          </button>
        ))}
        <Link
          to="/query"
          search={{
            env,
            sql: `select *\nfrom ${inSql(relation)}\nlimit 100`,
          }}
          className={cn(buttonVariants({ variant: 'outline' }), 'mt-2 ml-2.5')}
        >
          Write your own
        </Link>
      </nav>
      <Answered key={question.id} env={env} question={question} />
      <aside
        aria-label="How it was worked out"
        className="flex flex-col gap-7 border-t border-line px-4 py-6 text-[13px] lg:border-t-0 lg:border-l lg:px-[22px]"
      >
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
      </aside>
    </div>
  )
}

function Answered({ env, question }: { env: Env; question: Question }) {
  const answer = useAnswer(env, question.sql)
  const rows = answer?.result?.rows
  const said = rows ? question.says(rows) : null
  return (
    <section
      aria-label="The answer"
      aria-busy={!answer}
      className="flex min-w-0 flex-col gap-5 px-4 py-6 lg:px-7"
    >
      <div className="flex flex-col gap-1.5" aria-live="polite">
        <Quiet>{question.ask}</Quiet>
        {said ? (
          <>
            <h2 className="m-0 text-lg leading-tight font-semibold tracking-[-0.01em] [overflow-wrap:anywhere]">
              {said.title}
            </h2>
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
        <Problem>The lakehouse could not answer. {answer.error}</Problem>
      ) : null}
      {rows?.length ? (
        <Panel className="p-4 lg:p-5">
          {question.name ? (
            <Bars
              label={question.ask}
              rows={rows}
              name={question.name}
              value={question.value}
              strong
            />
          ) : (
            <dl className="m-0 grid gap-4 text-[13px] sm:grid-cols-3">
              {Object.entries(rows[0] ?? {}).map(([name, value]) => (
                <div key={name}>
                  <dt className="text-[12.5px] text-muted-foreground">
                    {name}
                  </dt>
                  <dd className="m-0 font-mono text-sm">
                    {typeof value === 'string' && Number.isNaN(Number(value))
                      ? dateWords(value)
                      : Number(value).toLocaleString('en-GB', {
                          maximumFractionDigits: 2,
                        })}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </Panel>
      ) : null}
      {rows ? <SaveQuestion env={env} question={question} /> : null}
    </section>
  )
}

function SaveQuestion({ env, question }: { env: Env; question: Question }) {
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
      {state === 'saved' ? (
        <p role="status" className="m-0 text-[13px] text-text-2">
          Saved. It is on the{' '}
          <Link to="/query" search={{ env }}>
            Query page
          </Link>
          , under its question.
        </p>
      ) : (
        <Button
          variant="outline"
          disabled={state === 'saving'}
          onClick={() => void save()}
        >
          {state === 'saving' ? 'Saving…' : 'Save this question'}
        </Button>
      )}
      <Problem>{error}</Problem>
    </div>
  )
}

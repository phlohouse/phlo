/** A finished change: what is live, how it went, and what is worth doing next. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  changeWhy,
  modelWhy,
  ownTable,
  rowsWords,
  tableOf,
  tableWords,
} from '@/lib/changes'
import { getFilesFrom, getNewTables } from '@/lib/data/api/after-live'
import { inSql, isBookkeeping } from '@/lib/table-facts'
import { dayAndClock, span, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { counted, listed, sentence } from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { useAssistant } from '@/components/ask/assistant'
import { ActionButton } from '@/components/phlo/action-button'
import { Button, buttonVariants } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import { StepList } from '@/components/ui/step-list'
import { DataTable } from '@/components/ui/table'
import { IfPage } from '@/components/phlo/if-page'
import type { FileFrom, NewTable } from '@/lib/data/api/after-live'
import type {
  Change,
  ChangeTry,
  LiveStep,
  ModelInChange,
  TriedTable,
} from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'
import type { DoneStep } from '@/components/ui/step-list'

const total = (step: LiveStep) =>
  step.steps.reduce((sum, each) => sum + each.seconds, 0)

/** The steps, with each table below the one that built them. */
function stepsOf({ steps, tables }: LiveStep): Array<DoneStep> {
  const tableSteps = tables.map((table): DoneStep => ({
    name: (
      <span className="font-mono text-[12.5px]">{tableOf(table.name)}</span>
    ),
    state: table.failed ? 'failed' : 'done',
    seconds: table.seconds,
    said: table.said,
    inside: true,
  }))
  const build = steps.findLastIndex(({ name }) => name.startsWith('Built'))
  return steps.flatMap(({ failed, ...step }, at) => [
    { ...step, state: failed ? 'failed' : 'done' } satisfies DoneStep,
    ...(at === build ? tableSteps : []),
  ])
}

function HowItWent({ step }: { step: LiveStep }) {
  return step.steps.length ? (
    <Block title="How it went" aside={span(total(step))} flush>
      <StepList label="How it went" steps={stepsOf(step)} />
    </Block>
  ) : null
}

const select = (relation: string) =>
  `select *\nfrom ${inSql(relation)}\nlimit 100`

/** The first one runs, and the others are there to switch to. */
const selects = (relations: Array<string>) =>
  relations
    .map((relation, at) =>
      at
        ? select(relation)
            .split('\n')
            .map((line) => `-- ${line}`)
            .join('\n')
        : select(relation),
    )
    .join('\n\n')

type Follow = {
  key: string
  about: string
  words: string
  act: React.ReactNode
}
const small = buttonVariants({ variant: 'outline', size: 'sm' })

function follows(
  env: Env,
  files: Array<FileFrom>,
  tables: Array<NewTable>,
  drafts: boolean,
  zone: string,
): Array<Follow> {
  const link = (id: string) => ({
    to: '/assets/$assetId' as const,
    params: { assetId: id },
    className: small,
  })
  return [
    ...files.map(({ id, next_at: next }) => ({
      key: `file:${id}`,
      about: id,
      words: `Has the new rows after its next run${next ? ` ${whenWords(next, zone, Date.now())}` : ''}.`,
      act: (
        <Link {...link(id)} search={{ env, dialog: 'materialize' }}>
          Send it now
        </Link>
      ),
    })),
    ...tables.flatMap(({ model, checks, ...table }) => {
      const own = table.columns.filter((column) => !isBookkeeping(column))
      const columns = own.length
      const undescribed = own.filter((column) => !column.description).length
      return [
        ...(undescribed
          ? [
              {
                key: `words:${model}`,
                about: model,
                words:
                  undescribed === columns
                    ? `Nobody has said what its ${counted(columns, 'column')} ${columns === 1 ? 'is' : 'are'}.`
                    : `${undescribed} of its ${counted(columns, 'column')} ${undescribed === 1 ? 'has' : 'have'} no description.`,
                act: (
                  <Link {...link(model)} search={{ env, tab: 'columns' }}>
                    {drafts ? 'Draft descriptions' : 'Describe them'}
                  </Link>
                ),
              },
            ]
          : []),
        ...(checks || !columns
          ? []
          : [
              {
                key: `check:${model}`,
                about: model,
                words: 'Nothing checks it yet.',
                act: (
                  <Link
                    {...link(model)}
                    search={{ env, tab: 'checks', dialog: 'audit' }}
                  >
                    Add a check
                  </Link>
                ),
              },
            ]),
      ]
    }),
  ]
}

const shownFollows = 6

/** Never a dead end: what follows from it, each with its button. */
function DoNext({ all }: { all: Array<Follow> }) {
  const [more, setMore] = React.useState(false)
  const shown = more ? all : all.slice(0, shownFollows)
  if (!all.length) return null
  return (
    <Block title="Worth doing next" flush>
      <ul aria-label="Worth doing next" className="m-0 list-none p-0">
        {shown.map(({ key, about, words, act }) => (
          <li
            key={key}
            className="flex items-center gap-3 border-b border-line-soft px-3 py-1.5 last:border-b-0"
          >
            <span className="min-w-0 flex-1 text-text-2">
              <span className="font-mono text-[12.5px] text-foreground">
                {tableOf(about)}
              </span>{' '}
              <span aria-hidden className="mx-0.5 text-faint">
                ·
              </span>{' '}
              {words}
            </span>
            {act}
          </li>
        ))}
      </ul>
      {all.length > shown.length ? (
        <div className="px-3 py-1.5">
          <Button variant="link" onClick={() => setMore(true)}>
            Show {counted(all.length - shown.length, 'more', 'more')}
          </Button>
        </div>
      ) : null}
    </Block>
  )
}

function LiveTables({
  env,
  change,
  run,
  relations,
  busy,
  onUndo,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
  relations: Map<string, string>
  busy: boolean
  onUndo: (model: string) => void
}) {
  const several = change.models.filter(({ undone }) => !undone).length > 1
  const now = ({ model, new: isNew, undone }: ModelInChange) => {
    if (undone) return isNew ? 'Not built any more' : 'As it was'
    const table = ownTable(model, run)
    if (!table) return isNew ? 'New' : 'New SQL'
    const rows = counted(table.rows_after ?? 0, 'row')
    return isNew ? `New, ${rows}` : rows
  }
  return (
    <DataTable
      label="What went live"
      frameless
      stacks
      rows={change.models}
      rowKey={(item) => item.model}
      columns={[
        {
          key: 'table',
          head: 'Table',
          kind: 'code',
          width: '210px',
          heads: true,
          title: (item) => item.model,
          cell: (item) => tableOf(item.model),
        },
        { key: 'now', head: 'Now', width: '130px', cell: now },
        {
          key: 'what',
          head: 'What happened',
          wrap: true,
          phone: 'line',
          cell: (item) => {
            const table = ownTable(item.model, run)
            if (item.undone)
              return `Undone by ${change.undone_models[item.model]?.by ?? 'someone'}`
            if (item.new)
              return modelWhy(change, item.model) || 'It is there now'
            return item.builds
              ? table
                ? tableWords(table)
                : 'Built again'
              : 'Its new words show on its page'
          },
        },
        {
          key: 'do',
          head: <span className="sr-only">What you can do</span>,
          width: '180px',
          cell: (item) =>
            item.undone || !item.builds ? null : (
              <span className="flex justify-end gap-3">
                <Link
                  to="/assets/$assetId"
                  params={{ assetId: item.model }}
                  search={{ env }}
                >
                  Open
                </Link>
                {relations.has(item.model) ? (
                  <IfPage name="query">
                    <Link
                      to="/query"
                      search={{
                        env,
                        sql: select(relations.get(item.model) ?? ''),
                      }}
                    >
                      Query it
                    </Link>
                  </IfPage>
                ) : null}
                {several ? (
                  <ActionButton
                    operation="v1_change_undo"
                    variant="link"
                    aria-label={`Undo ${tableOf(item.model)}`}
                    disabled={busy}
                    onClick={() => onUndo(item.model)}
                  >
                    Undo
                  </ActionButton>
                ) : null}
              </span>
            ),
        },
      ]}
    />
  )
}

const isLiveWords = (change: Change, kept: Array<ModelInChange>) =>
  kept.length > 1
    ? `${counted(kept.length, 'model')} are live`
    : change.models.length === 1
      ? 'It is live'
      : `${tableOf(kept[0].model)} is live`

function builtWords(change: Change, step: LiveStep, tables: Array<TriedTable>) {
  if (step.build === 'failed')
    return 'The text is live, and its tables were not all built.'
  const seconds = change.builds ? total(step) : 0
  const built = seconds ? `Built in ${span(seconds)}. ` : ''
  return `${built}${sentence(rowsWords(tables))}`
}

function Live({
  env,
  change,
  step,
  run,
  busy,
  onUndo,
  onBack,
}: ResultProps & { step: LiveStep }) {
  const zone = useTimeZone()
  const { ready } = useAssistant()
  const kept = change.models.filter(({ undone }) => !undone)
  const built = kept.filter(({ builds }) => builds)
  const names = built.map(({ model }) => model)
  const fresh = built.filter((item) => item.new).map(({ model }) => model)
  const changed = names.filter((name) => !fresh.includes(name))
  const back = new Set(
    change.models.flatMap(({ model, undone }) =>
      undone ? tableOf(model) : [],
    ),
  )
  const wentLive = (run?.current ? run.tables : []).filter(
    ({ table }) => !back.has(tableOf(table)),
  )
  const files = useRead(
    ['files-from', env, ...changed],
    () => getFilesFrom({ data: { env, models: changed } }),
    changed.length > 0,
  ).value
  const tables = useRead(
    ['new-tables', env, ...names],
    () => getNewTables({ data: { env, models: names } }),
    names.length > 0,
  ).value
  const relations = new Map(
    (tables ?? []).flatMap(({ model, relation }) =>
      relation ? [[model, relation] as const] : [],
    ),
  )
  const toQuery = (fresh.length ? fresh : names).flatMap(
    (name) => relations.get(name) ?? [],
  )
  const failed = step.build === 'failed'
  return (
    <>
      <PickHeader
        title={isLiveWords(change, kept)}
        onBack={onBack}
        actions={
          toQuery.length && !failed ? (
            <IfPage name="query">
              <Link
                to="/query"
                search={{ env, sql: selects(toQuery) }}
                className={buttonVariants()}
              >
                Query the {fresh.length ? 'new ' : ''}
                {toQuery.length === 1 ? 'table' : 'tables'}
              </Link>
            </IfPage>
          ) : null
        }
      >
        {builtWords(change, step, wentLive)} Put live by {step.by},{' '}
        {dayAndClock(step.at, zone)}
        {step.commit ? `, commit ${step.commit.slice(0, 7)}` : ''}.
      </PickHeader>
      {failed ? (
        <Notice strip tone="bad">
          {sentence(step.said ?? 'Its tables were not built again.')}
          <CommandLine command={`phlo run --select ${step.assets.join(',')}`} />
        </Notice>
      ) : null}
      <LiveTables
        env={env}
        change={change}
        run={run}
        relations={relations}
        busy={busy}
        onUndo={onUndo}
      />
      {failed ? null : (
        <DoNext
          all={follows(
            env,
            files ?? [],
            (tables ?? []).filter(({ model }) => fresh.includes(model)),
            ready,
            zone,
          )}
        />
      )}
      <HowItWent step={step} />
    </>
  )
}

export type ResultProps = {
  env: Env
  change: Change
  run: ChangeTry | null
  busy: boolean
  onUndo: (model: string) => void
  onBack: () => void
}

export function Result(props: ResultProps) {
  const { change, onBack } = props
  const zone = useTimeZone()
  const { live, undone } = change
  const names = listed(change.models.map(({ model }) => tableOf(model)))
  if (live && !undone) return <Live {...props} step={live} />
  if (!undone)
    return (
      <>
        <PickHeader title="Thrown away" onBack={onBack}>
          It never went live, and nothing in the project changed.
        </PickHeader>
        {changeWhy(change) ? (
          <Block title="What it was for">{changeWhy(change)}</Block>
        ) : null}
      </>
    )
  return (
    <>
      <PickHeader title="Undone" onBack={onBack}>
        By {undone.by}, {dayAndClock(undone.at, zone)}
        {undone.commit ? `, commit ${undone.commit.slice(0, 7)}` : ''}. The
        files of {names} say what they said before.
      </PickHeader>
      {undone.build === 'failed' ? (
        <Notice strip tone="bad">
          The text is back, but its tables were not built again.{' '}
          {sentence(undone.said ?? '')}
        </Notice>
      ) : null}
      {change.models.some((item) => item.new && item.builds) ? (
        <Notice strip tone="quiet">
          The new {change.models.length === 1 ? 'table is' : 'tables are'} not
          built any more. What was built stays until someone deletes it.
        </Notice>
      ) : null}
      <HowItWent step={undone} />
    </>
  )
}

/** One change to a model: its text, what it does to the tables, and the way to live. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { CheckIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import {
  deleteTry,
  editChange,
  getChange,
  moveChange,
} from '@/lib/data/api/changes'
import { getTableMap } from '@/lib/data/api/tables'
import {
  changeTitle,
  downstreamWords,
  filesWords,
  headline,
  stateWords,
  tableOf,
  tableWords,
  triedTables,
  verdicts,
} from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { day, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { counted, number } from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { PageTitle, Panel } from '@/components/activity/panel'
import { BeforeAfter } from '@/components/changes/before-after'
import { ConfirmStep } from '@/components/changes/confirm'
import { NextStep, isBusy } from '@/components/changes/next-step'
import { Talk } from '@/components/changes/talk'
import { useActs } from '@/components/changes/use-change'
import { ActionButton } from '@/components/phlo/action-button'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { TextDiff } from '@/components/phlo/text-diff'
import { SqlEditor } from '@/components/query/sql-editor'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Labelled } from '@/components/ui/field'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Textarea } from '@/components/ui/input'
import { Notice } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Step } from '@/components/changes/confirm'
import type { Acts } from '@/components/changes/use-change'
import type { Change, ChangeTry } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/changes/$changeId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps: { env } }) =>
    getChange({ data: { env, id: params.changeId } }),
  head: ({ loaderData }) => ({
    meta: [
      { title: `${loaderData ? changeTitle(loaderData) : 'Change'} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such change"
      action={<Link to="/changes">See all changes</Link>}
    />
  ),
  component: ChangePage,
})

function ChangePage() {
  const change = Route.useLoaderData()
  const { env } = Route.useSearch()
  const acts = useActs()
  const [step, setStep] = React.useState<Step | null>(null)
  const [editing, setEditing] = React.useState(false)
  const open = isOpen(change)
  const busy = isBusy(change)
  useRefresh(busy ? 2 : 30, !editing)
  const run =
    change.tries.find((item) => item.current) ?? change.tries.at(0) ?? null
  const state = stateWords[change.state]
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Changes', to: '/changes' }]}
        title={changeTitle(change)}
        actions={
          <>
            <Badge variant={state.tone} size="lg">
              {state.words}
            </Badge>
            {open && !busy && !editing ? (
              <>
                <ActionButton
                  operation="v1_change_throw_away"
                  variant="outline"
                  disabled={acts.busy}
                  onClick={() =>
                    void acts.act(() =>
                      moveChange({
                        data: { env, id: change.id, to: 'throw-away' },
                      }),
                    )
                  }
                >
                  Throw it away
                </ActionButton>
                <ActionButton
                  operation="v1_change_edit"
                  variant="outline"
                  onClick={() => setEditing(true)}
                >
                  Change it again
                </ActionButton>
              </>
            ) : null}
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @5xl/page:flex-row @5xl/page:overflow-visible">
        <div className="flex min-w-0 flex-1 flex-col gap-4 p-3 @two/page:p-4 @5xl/page:overflow-y-auto">
          {editing ? (
            <Edit
              env={env}
              change={change}
              acts={acts}
              onClose={() => setEditing(false)}
            />
          ) : (
            <>
              <Found env={env} change={change} run={run} />
              {change.contents.map((file) => (
                <TextDiff key={file.path} {...file} />
              ))}
              {run ? <Numbers env={env} change={change} run={run} /> : null}
            </>
          )}
          <Talk env={env} change={change} acts={acts} />
        </div>
        <SidePanel
          name="change"
          usual={340}
          from="xl"
          aria-label="More about this change"
        >
          {editing ? null : (
            <NextStep env={env} change={change} acts={acts} onStep={setStep} />
          )}
          {run ? <Checked run={run} /> : null}
          {run ? (
            <Copy env={env} change={change} run={run} acts={acts} />
          ) : null}
          <SideSection title="From the terminal">
            <CommandLine command={`phlo change show ${change.id}`} />
          </SideSection>
        </SidePanel>
      </div>
      {step ? (
        <ConfirmStep
          env={env}
          change={change}
          step={step}
          acts={acts}
          onClose={() => setStep(null)}
        />
      ) : null}
    </>
  )
}

/** The files that phlo writes from the table of a model, however far on. */
function useFiles(env: Env, { model, builds, new_model: isNew }: Change) {
  const map = useRead(
    ['map', env, model],
    () => getTableMap({ data: { env, table: model } }),
    builds && !isNew,
  ).value
  if (!map) return []
  return [...map.direct.tables, ...map.further.tables].flatMap((table) =>
    table.kind === 'file' ? table.asset_id : [],
  )
}

function plainTitle(change: Change) {
  const name = tableOf(change.model)
  if (change.builds)
    return change.new_model ? `A new table, ${name}` : `New SQL for ${name}`
  if (change.model === 'descriptions') return 'What several tables are'
  return name === 'semantic' ? 'The project’s metrics' : `What ${name} is`
}

/** What is live, and what stays as it was. */
function whatIsLive(
  change: Change,
  run: ChangeTry | null,
  files: Array<string>,
) {
  if (change.state === 'live') return filesWords(files)
  if (!isOpen(change)) return null
  if (run?.current && run.status !== 'running' && run.tables.length)
    return downstreamWords(change, run, files)
  if (!change.builds)
    return 'Nothing is live yet. No table is built again for it.'
  return change.new_model
    ? 'Nothing is live yet.'
    : 'Nothing is live yet. The live table carries on as it was.'
}

function Title({
  env,
  change,
  run,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
}) {
  const files = useFiles(env, change)
  return (
    <PageTitle
      title={run?.current ? headline(change, run) : plainTitle(change)}
    >
      {whatIsLive(change, run, files)}
    </PageTitle>
  )
}

/** What the change does, in a sentence, what it is for, and what is wrong with it. */
function Found({
  env,
  change,
  run,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
}) {
  const why = change.note.split('\n').slice(1).join('\n').trim()
  const sentBack = change.state === 'sent_back' ? change.decision?.said : null
  const errors = (run?.assets ?? []).filter((asset) => asset.error)
  return (
    <>
      <Title env={env} change={change} run={run} />
      {why ? (
        <p className="m-0 max-w-[90ch] text-[13px] leading-normal whitespace-pre-line text-text-2">
          {why}
        </p>
      ) : null}
      <Notice tone="warn">{sentBack}</Notice>
      {run && !run.current && isOpen(change) ? (
        <Notice tone="warn">
          The text changed since it was tried, so the numbers below are about an
          earlier one. Try it again.
        </Notice>
      ) : null}
      <Notice tone="bad" className="whitespace-pre-line">
        {run?.error}
      </Notice>
      {errors.map((asset) => (
        <Notice key={asset.key} tone="bad">
          {errors.length > 1 ? `${tableOf(asset.key)}: ` : ''}
          {asset.reason}
          <Fold title="The whole error">
            <pre className="m-0 font-mono text-[12.5px] whitespace-pre-wrap [overflow-wrap:anywhere]">
              {asset.error}
            </pre>
          </Fold>
        </Notice>
      ))}
    </>
  )
}

function Edit({
  env,
  change,
  acts,
  onClose,
}: {
  env: Env
  change: Change
  acts: Acts
  onClose: () => void
}) {
  const [note, setNote] = React.useState(change.note)
  const [contents, setContents] = React.useState<Record<string, string>>(
    Object.fromEntries(
      change.contents.map((file) => [file.path, file.content]),
    ),
  )
  const save = async () => {
    const went = await acts.act(() =>
      editChange({
        data: { env, id: change.id, digest: change.digest, note, contents },
      }),
    )
    if (went) onClose()
  }
  return (
    <>
      <Labelled label="What is it for? The first line is its title.">
        <Textarea
          aria-label="What is it for?"
          placeholder="Leave out cancelled orders"
          rows={3}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </Labelled>
      {change.contents.map(({ path, before }) => (
        <Panel key={path} className="overflow-hidden">
          <div className="border-b border-line px-[18px] py-2.5 font-mono text-[12.5px] text-text-2">
            {path}
          </div>
          <div
            style={{
              height: `clamp(120px, ${contents[path].split('\n').length * 22 + 22}px, 60dvh)`,
            }}
          >
            <SqlEditor
              value={contents[path]}
              before={before ?? undefined}
              label={`Text of ${path}`}
              className="h-full"
              onChange={(text) =>
                setContents((now) => ({ ...now, [path]: text }))
              }
            />
          </div>
        </Panel>
      ))}
      {acts.error ? <Notice tone="bad">{acts.error}</Notice> : null}
      <div className="flex gap-2">
        <Button disabled={acts.busy} onClick={() => void save()}>
          {acts.busy ? 'Saving…' : 'Save'}
        </Button>
        <Button variant="outline" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </>
  )
}

const shownTables = 10

/** Rows before and after, and every other table that comes out different. */
function Numbers({
  env,
  change,
  run,
}: {
  env: Env
  change: Change
  run: ChangeTry
}) {
  const [picked, setPicked] = React.useState<string>()
  const [all, setAll] = React.useState(false)
  const different = triedTables(change, run).filter((table) => !table.same)
  const now =
    different.find((table) => table.table === picked) ?? different.at(0)
  const same = run.tables.length - different.length
  if (!now) return null
  const shown = all ? different : different.slice(0, shownTables)
  return (
    <>
      <BeforeAfter
        env={env}
        change={change.id}
        name={run.name}
        tables={different}
        picked={now}
        onPick={setPicked}
      />
      {run.tables.length > 1 ? (
        <section className="flex flex-col gap-2.5">
          <div className="flex items-baseline gap-2.5">
            <Heading level={3}>Every table it touches</Heading>
            <span className="text-[13px] text-muted-foreground">
              {counted(run.tables.length, 'table')} built on a private copy
            </span>
          </div>
          <DataTable
            label="Every table it touches"
            stacks
            rows={shown}
            rowKey={(table) => table.table}
            isSelected={(table) => table === now}
            columns={[
              {
                key: 'table',
                head: 'Table',
                kind: 'code',
                heads: true,
                title: (table) => table.table,
                cell: (table) => (
                  <RowButton onClick={() => setPicked(table.table)}>
                    {tableOf(table.table)}
                  </RowButton>
                ),
              },
              {
                key: 'rows',
                head: 'Rows',
                kind: 'number',
                width: '220px',
                cell: (table) =>
                  `${table.rows_before === null ? 'none' : number(table.rows_before)} → ${number(table.rows_after ?? 0)}`,
              },
              {
                key: 'what',
                head: 'What happens',
                wrap: true,
                phone: 'line',
                cell: tableWords,
              },
            ]}
            footer={
              same || different.length > shown.length ? (
                <>
                  {different.length > shown.length ? (
                    <Button variant="link" onClick={() => setAll(true)}>
                      Show {counted(different.length - shown.length, 'more')}{' '}
                      that change
                    </Button>
                  ) : null}
                  {same ? (
                    <span className="ml-auto">
                      {number(same)} came out exactly the same
                    </span>
                  ) : null}
                </>
              ) : undefined
            }
          />
        </section>
      ) : null}
    </>
  )
}

const signs = {
  ok: { Icon: CheckIcon, look: 'bg-ok-soft text-ok-ink' },
  warn: { Icon: TriangleAlertIcon, look: 'bg-warn-soft text-warn-ink' },
  bad: { Icon: XIcon, look: 'bg-bad-soft text-bad-ink' },
}

function Checked({ run }: { run: ChangeTry }) {
  const found = verdicts(run)
  if (!found.length) return null
  return (
    <SideSection title="Checked for you">
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {found.map(({ tone, words, about }) => {
          const { Icon, look } = signs[tone]
          return (
            <li key={words} className="flex gap-2.5">
              <span
                className={cn(
                  'flex size-5 shrink-0 items-center justify-center rounded-full',
                  look,
                )}
              >
                <Icon aria-hidden className="size-3" />
              </span>
              <span className="min-w-0">
                {words}
                {about ? (
                  <span className="line-clamp-4 block text-[12.5px] [overflow-wrap:anywhere] text-muted-foreground">
                    {about}
                  </span>
                ) : null}
              </span>
            </li>
          )
        })}
      </ul>
      {run.warnings.map((warning) => (
        <Notice key={warning} tone="warn">
          {warning}
        </Notice>
      ))}
    </SideSection>
  )
}

function Copy({
  env,
  change,
  run,
  acts,
}: {
  env: Env
  change: Change
  run: ChangeTry
  acts: Acts
}) {
  const zone = useTimeZone()
  const [deleting, setDeleting] = React.useState<string | null>(null)
  useRefresh(3, deleting === run.name)
  if (run.status === 'running') return null
  return (
    <SideSection title="The private copy">
      <p className="m-0 leading-normal text-text-2">
        {run.partition ? `Built for ${run.partition}. ` : ''}Kept until{' '}
        {day(run.expires_at, zone)}, then deleted. The live tables were only
        read.
      </p>
      <div>
        <ActionButton
          operation="v1_change_try_delete"
          variant="outline"
          disabled={acts.busy || deleting === run.name}
          onClick={() =>
            void acts
              .act(() =>
                deleteTry({ data: { env, id: change.id, name: run.name } }),
              )
              .then((went) => went && setDeleting(run.name))
          }
        >
          {deleting === run.name ? 'Being deleted…' : 'Delete it now'}
        </ActionButton>
      </div>
    </SideSection>
  )
}

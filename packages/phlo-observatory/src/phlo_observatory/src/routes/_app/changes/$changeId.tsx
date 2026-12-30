/** One change: the models it holds, what each does to the tables, and the way to live and back. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getChange } from '@/lib/data/api/changes'
import { isOver } from '@/lib/data/api/host'
import {
  changeTitle,
  changeWhy,
  failing,
  furtherTables,
  stateWords,
  triedFor,
} from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { span, useTimeZone, whenWords } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { AboutChange } from '@/components/changes/about-change'
import { Actions, isMoved, reviews } from '@/components/changes/actions'
import { ChangeList } from '@/components/changes/change-list'
import { ConfirmUndo } from '@/components/changes/confirm'
import { FurtherPane, LeftOutPane, ModelPane } from '@/components/changes/panes'
import { Plan } from '@/components/changes/plan'
import { Result } from '@/components/changes/result'
import { useMoves } from '@/components/changes/use-moves'
import { HostProgress } from '@/components/host/change-dialog'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/input'
import { Notice } from '@/components/ui/notice'
import { Block, Split } from '@/components/ui/split'
import { requirePage } from '@/lib/capability-pages'
import type { Moves } from '@/components/changes/use-moves'
import type { Undo } from '@/components/changes/confirm'
import type { Env } from '@/lib/data/types'
import type { Change, ChangeTry } from '@/lib/data/api/changes'

export const Route = createFileRoute('/_app/changes/$changeId')({
  validateSearch: z.object({
    /** The model or table of the change that is open. */
    model: z.string().max(512).optional().catch(undefined),
    /** The whole change is open: what goes live, or how that went. */
    all: z.literal(true).optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps: { env }, context }) => {
    requirePage('changes', context)
    return getChange({ data: { env, id: params.changeId } })
  },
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

const doing: Record<string, { doing: string; done: string }> = {
  'changes.try': { doing: 'Trying it on a private copy', done: 'It was tried' },
  'changes.live': { doing: 'Putting it live', done: 'It is live' },
  'changes.undo': { doing: 'Undoing it', done: 'It is undone' },
}

/** How far it is: "Tried at 23:04, in 2.9 s", "Live since 23:06" */
function useMeta(change: Change, run: ChangeTry | null, busy: boolean) {
  const zone = useTimeZone()
  const at = (moment: string) => whenWords(moment, zone, Date.now())
  if (busy && change.job)
    return doing[change.job.kind]?.doing ?? 'Working on it'
  if (change.undone) return `Undone ${at(change.undone.at)}`
  if (change.live)
    return `Live since ${at(change.live.at).replace(/^(at|on) /, '')}`
  if (!isOpen(change)) return undefined
  if (!change.builds) return 'No table is built for it'
  if (!run) return 'Not tried yet'
  if (!run.current) return 'Not tried since the last edit'
  if (run.status === 'interrupted') return 'The try was cut off'
  return `Tried ${at(run.created_at)}, in ${span(triedFor(run))}`
}

/** What the lakehouse's computer does with it now, or why that did not work. */
function Going({
  change,
  run,
  busy,
}: {
  change: Change
  run: ChangeTry | null
  busy: boolean
}) {
  const { job } = change
  if (!job) return null
  if (busy)
    return (
      <Block title={doing[job.kind]?.doing ?? 'Working on it'}>
        <div className="flex flex-col gap-2">
          <HostProgress
            job={job}
            doing=""
            done={doing[job.kind]?.done ?? 'Done'}
          />
        </div>
      </Block>
    )
  // A try that ran says itself what went wrong with it, and so does a finished change.
  const told = job.kind === 'changes.try' ? run?.current : !isOpen(change)
  return isOver(job) && job.state !== 'done' && !told ? (
    <Block title="It did not work">
      <div className="flex flex-col gap-2">
        <HostProgress job={job} doing="" done="" />
      </div>
    </Block>
  ) : null
}

/** What other people did that whoever writes it has to know. */
function Reviewed({ change }: { change: Change }) {
  const sentBack = change.state === 'sent_back' ? change.decision?.said : null
  return (
    <>
      {isMoved(change) ? (
        <Notice strip tone="warn">
          <span className="font-medium">The live model changed since.</span>{' '}
          Someone put another text live after this one was written. Compare
          yours with it first, so that theirs isn’t lost.
        </Notice>
      ) : null}
      {sentBack ? (
        <Notice strip tone="warn">
          <span className="font-medium">
            {change.decision?.by} asked for a change.
          </span>{' '}
          {sentBack}
        </Notice>
      ) : null}
      {change.cannot_approve && change.state === 'review' ? (
        <Notice strip tone="info">
          {change.review_required
            ? 'It waits for a review. Someone else has to approve it before it can go live.'
            : 'It waits for a review. You can also put it live without one.'}
        </Notice>
      ) : null}
    </>
  )
}

/** What everyone has to know first, whichever part of the change is open. */
function First({
  change,
  run,
  moves,
  busy,
}: {
  change: Change
  run: ChangeTry | null
  moves: Moves
  busy: boolean
}) {
  const open = isOpen(change)
  return (
    <>
      <Going change={change} run={run} busy={busy} />
      <Notice strip tone="bad">
        {moves.error}
      </Notice>
      {open ? <Reviewed change={change} /> : null}
      {run && !run.current && open && !busy ? (
        <Notice strip tone="warn">
          The text changed since it was tried, so its numbers are about an
          earlier one.
        </Notice>
      ) : null}
      {run?.current && run.error ? (
        <Notice strip tone="bad" className="whitespace-pre-line">
          {run.error}
        </Notice>
      ) : null}
    </>
  )
}

/** Says what has to be different, and sends the change back. */
function SendBack({ moves, onClose }: { moves: Moves; onClose: () => void }) {
  const [said, setSaid] = React.useState('')
  return (
    <Block title="What should be different?">
      <form
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          void moves.sendBack(said).then((went) => went && onClose())
        }}
      >
        <Textarea
          aria-label="What should be different?"
          rows={3}
          value={said}
          onChange={(event) => setSaid(event.target.value)}
        />
        <div className="flex gap-2">
          <Button type="submit" disabled={moves.busy || !said.trim()}>
            Send it back
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
        </div>
      </form>
    </Block>
  )
}

/** What is open: what someone picked, or what matters most now. */
function openPart(
  change: Change,
  run: ChangeTry | null,
  { model, all }: { model?: string; all?: true },
) {
  const known = [
    ...change.models.map((item) => item.model),
    ...furtherTables(change, run).map(({ table }) => table),
    ...change.left_out.map((item) => item.model),
  ]
  if (all) return null
  if (model && known.includes(model)) return model
  if (!isOpen(change) || reviews(change) || change.state === 'approved')
    return null
  return (failing(change, run).at(0) ?? change.models[0]).model
}

/** Until its tables are built it is not live, nor undone, whatever is written already. */
function asYet(change: Change): Change {
  if (!change.job || isOver(change.job)) return change
  if (change.undone?.build === 'running')
    return { ...change, undone: null, state: 'live' }
  if (!change.undone && change.live?.build === 'running')
    return { ...change, live: null, state: 'draft' }
  return change
}

/** The whole change: what goes live, or how that went. */
function WholePart({
  env,
  change,
  run,
  moves,
  busy,
  onUndo,
  onBack,
}: Omit<PartProps, 'picked' | 'editing' | 'onEdit' | 'onPick'>) {
  if (!isOpen(change))
    return (
      <Result
        env={env}
        change={change}
        run={run}
        busy={busy}
        onUndo={onUndo}
        onBack={onBack}
      />
    )
  const why = changeWhy(change)
  const waits = change.review_required && change.state !== 'approved'
  const cannot = busy || waits || failing(change, run).length > 0
  return (
    <>
      {why ? <Block title="What it is for">{why}</Block> : null}
      <Plan
        env={env}
        change={change}
        run={run}
        onBack={onBack}
        onGo={cannot ? null : () => void moves.putLive(false)}
      />
    </>
  )
}

type PartProps = {
  env: Env
  change: Change
  run: ChangeTry | null
  moves: Moves
  busy: boolean
  /** The model or table that is open, or null for the whole change. */
  picked: string | null
  /** The model whose text is being written. */
  editing: string | null
  onEdit: (model: string | null) => void
  onUndo: (model: string) => void
  onPick: (model: string) => void
  onBack: () => void
}

/** The part of the change that is open. */
function Part({ picked, editing, onEdit, onPick, ...props }: PartProps) {
  const { env, change, run, moves, busy, onUndo, onBack } = props
  const names = change.models.map(({ model }) => model)
  const at = picked === null ? -1 : names.indexOf(picked)
  const step = (to: number) =>
    at >= 0 && names[to] ? () => onPick(names[to]) : undefined
  const item = change.models.find(({ model }) => model === picked)
  if (item)
    return (
      <ModelPane
        key={item.model}
        env={env}
        change={change}
        item={item}
        run={run}
        moves={moves}
        busy={busy}
        editing={editing === item.model}
        onEdit={(now) => onEdit(now ? item.model : null)}
        onUndo={onUndo}
        onBack={onBack}
        {...(names.length > 1
          ? { previous: step(at - 1), next: step(at + 1) }
          : {})}
      />
    )
  const further = furtherTables(change, run).find(
    ({ table }) => table === picked,
  )
  if (further && run)
    return (
      <FurtherPane
        key={further.table}
        env={env}
        change={change}
        run={run}
        table={further}
        onBack={onBack}
      />
    )
  const left = change.left_out.find(({ model }) => model === picked)
  return left ? (
    <LeftOutPane
      key={left.model}
      env={env}
      change={change}
      item={left}
      moves={moves}
      busy={busy}
      onBack={onBack}
    />
  ) : (
    <WholePart {...props} />
  )
}

/** The try of the text as it is, or else the last one. */
const lastTry = ({ tries }: Change) =>
  tries.find((item) => item.current) ?? tries.at(0) ?? null

function ChangePage() {
  const change = asYet(Route.useLoaderData())
  const search = Route.useSearch()
  const { env } = search
  const navigate = Route.useNavigate()
  const moves = useMoves(env, change)
  const [undo, setUndo] = React.useState<Undo | null>(null)
  const [editing, setEditing] = React.useState<string | null>(null)
  const [sending, setSending] = React.useState(false)
  const open = isOpen(change)
  const working = change.job !== null && !isOver(change.job)
  const busy = working || moves.busy
  useRefresh(working ? 2 : 30, editing === null && !sending)
  const run = lastTry(change)
  const picked = openPart(change, run, search)
  const go = (next: { model?: string; all?: true }, replace = true) => {
    setEditing(null)
    void navigate({
      search: (previous) => ({
        ...previous,
        model: next.model,
        all: next.all,
      }),
      replace,
    })
  }
  const pick = (model: string | null) =>
    go(model === null ? { all: true } : { model })
  const back = () => go({})
  const plan = () => go({ all: true }, false)
  const meta = useMeta(change, run, working)

  const state = stateWords[change.state]
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Changes', to: '/changes' }]}
        title={changeTitle(change)}
        views={
          change.state === 'draft' || change.state === 'live' ? undefined : (
            <Badge variant={state.tone}>{state.words}</Badge>
          )
        }
        meta={meta}
        actions={
          working || editing !== null || sending ? undefined : (
            <Actions
              change={change}
              run={run}
              moves={moves}
              planned={open && picked === null}
              onPlan={plan}
              onNotYet={() => pick(change.models[0].model)}
              onSendBack={() => setSending(true)}
              onUndo={() => setUndo({})}
            />
          )
        }
      />
      <Split
        name="change"
        side="slim"
        picked={Boolean(search.model ?? search.all)}
        list={
          <>
            <ChangeList
              env={env}
              change={change}
              run={run}
              moves={moves}
              busy={busy}
              picked={picked}
              onPick={pick}
            />
            <AboutChange
              env={env}
              change={change}
              run={run}
              moves={moves}
              busy={busy}
            />
          </>
        }
        detail={
          <>
            <First change={change} run={run} moves={moves} busy={working} />
            {sending ? (
              <SendBack moves={moves} onClose={() => setSending(false)} />
            ) : null}
            <Part
              env={env}
              change={change}
              run={run}
              moves={moves}
              busy={busy}
              picked={picked}
              editing={editing}
              onEdit={setEditing}
              onUndo={(model) => setUndo({ model })}
              onPick={pick}
              onBack={back}
            />
          </>
        }
      />
      {undo ? (
        <ConfirmUndo
          change={change}
          undo={undo}
          moves={moves}
          onClose={() => setUndo(null)}
        />
      ) : null}
    </>
  )
}

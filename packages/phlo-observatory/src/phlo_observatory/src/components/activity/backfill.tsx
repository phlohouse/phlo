/** A load of many days: how far it is, how each day went, and stopping all of it. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { useJobName } from '@/components/pipelines/job-name'
import {
  doneWords,
  leftWords,
  partKind,
  partName,
  partsWords,
  restCommand,
  shareDone,
  stretchWords,
} from '@/lib/backfills'
import { cancelBackfill, getBackfill } from '@/lib/data/api/activity'
import { moment, span, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import {
  are,
  counted,
  listed,
  number,
  sentence,
  tableName,
  teamName,
} from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { FewLines } from '@/components/activity/few-lines'
import {
  RetryButtons,
  RetryProgress,
  useRetries,
} from '@/components/activity/retry'
import { askedBy } from '@/components/activity/run'
import { runName, stateLabel, stateMark } from '@/components/activity/run-list'
import { ActionButton } from '@/components/phlo/action-button'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FactStrip } from '@/components/ui/facts'
import { PartGrid, ProgressBar, StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  BackToList,
  Block,
  Line,
  Lines,
  ListPad,
  PickHeader,
} from '@/components/ui/split'
import type { Steps } from '@/components/activity/cause'
import type { Fact } from '@/components/ui/facts'
import type { PartMark, PartRow } from '@/components/ui/marks'
import type { Backfill } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

export const isGoing = ({ state }: Pick<Backfill['run'], 'state'>) =>
  state === 'running' || state === 'waiting'

/** Reads a load, for the pane beside a list. */
export function BackfillPane({
  env,
  id,
  ...steps
}: Steps & { env: Env; id: string }) {
  const read = useRead(['backfill', env, id], () =>
    getBackfill({ data: { env, id } }),
  )
  return read.value ? (
    <BackfillView load={read.value} {...steps} />
  ) : (
    <ListPad>
      <BackToList onBack={steps.onBack} />
      <Ready read={read} lines={8}>
        {() => null}
      </Ready>
    </ListPad>
  )
}

export function BackfillView({
  load,
  alone = false,
  ...steps
}: Steps & {
  load: Backfill
  /** It has a page to itself. */
  alone?: boolean
}) {
  const { env, run, progress, parts, rest, reasons, stopping } = load
  const zone = useTimeZone()
  const going = isGoing(run)
  const kind = partKind(progress)
  const title = runName(run, useJobName())
  const left = going ? null : restCommand(load)
  const days = new Map(parts.map((part) => [part.run_id, part.partition]))
  // Tables that are built once, after the days, can fail too.
  const onlyDays = load.retry_run_ids.every((id) => days.has(id))
  const retries = useRetries({
    env,
    reasonId: `load-${progress.id}`,
    runIds: load.retry_run_ids,
    nameOf: (id) => {
      const day = days.get(id)
      return day ? partName(day) : title
    },
  })
  const current = parts.find((part) => part.run_id === run.run_id)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={stateMark[run.state]} />}
        title={title}
        code={run.table_count > 0}
        {...steps}
        actions={
          <>
            {going && !stopping ? <StopButton load={load} /> : null}
            {alone ? null : (
              <Link
                to="/runs/loads/$loadId"
                params={{ loadId: progress.id }}
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                Open
              </Link>
            )}
          </>
        }
      >
        {summary(load, zone)}
      </PickHeader>
      <RetryProgress env={env} retries={retries} />
      <div className="shrink-0 border-b border-line px-3 py-2.5">
        <ProgressBar
          label={doneWords(progress)}
          share={shareDone(progress)}
          bad={progress.failed / progress.total}
        />
      </div>
      <FactStrip items={facts(load, zone)} />
      {load.goes_on_regardless ? (
        <Notice strip>
          This load was stopped, and the command that starts its {kind}s goes
          on. Press Ctrl-C where it runs.
        </Notice>
      ) : null}
      {reasons.length ? (
        <Block title="Why it failed">
          <Lines label="Why it failed">
            {reasons.map((reason) => (
              <Line
                key={reason.id}
                mark={<StateMark tone="bad" />}
                aside={counted(reason.count, 'run')}
              >
                <Link
                  to="/runs/causes/$causeId"
                  params={{ causeId: reason.id }}
                  search={{ env, range: '30d' }}
                >
                  {reason.title}
                </Link>
              </Line>
            ))}
          </Lines>
          <div className="mt-2 flex flex-wrap gap-1.5 empty:hidden">
            <RetryButtons
              retries={retries}
              one={
                onlyDays
                  ? `Try the failed ${kind} again`
                  : 'Try what failed again'
              }
              every={
                onlyDays
                  ? `Run the ${partsWords(progress, retries.names.size)} that failed`
                  : 'Try what failed again'
              }
            />
          </div>
        </Block>
      ) : null}
      {left ? (
        <Block title="Load the rest">
          <CommandLine command={left} />
        </Block>
      ) : null}
      {/* On a wide page the days leave room for the rest beside them. */}
      <div className="grid shrink-0 grid-cols-1 @min-[1000px]:grid-cols-[524px_minmax(0,1fr)] @min-[1000px]:border-b @min-[1000px]:border-line @min-[1000px]:[&>section]:border-b-0">
        <Days load={load} />
        <div className="min-w-0 @min-[1000px]:border-l @min-[1000px]:border-line">
          {rest.length ? (
            <Block title="Built once, and not for each day" flush>
              <Rest env={env} rest={rest} />
            </Block>
          ) : null}
          {run.state === 'waiting' ? null : (
            <FewLines
              env={env}
              runId={run.run_id}
              title={`Log${current ? ` of ${partName(current.partition)}` : ''}`}
              zone={zone}
              otherwise={
                going
                  ? 'Nothing has been written yet.'
                  : 'phlo kept no lines of this run.'
              }
            />
          )}
        </div>
      </div>
    </>
  )
}

/** How it is doing, in a sentence or two. */
function summary(
  { run, progress, stopping, observed_at: now }: Backfill,
  zone: string,
) {
  const which = `${partsWords(progress)}, ${stretchWords(progress)}`
  if (stopping)
    return `${sentence(which)}. It is being stopped. What is loading now may finish first.`
  const left = leftWords(progress)
  if (run.state === 'running')
    return `Loading ${which}.${left ? ` ${sentence(left)} left.` : ''}`
  if (run.state === 'waiting')
    return `${sentence(which)}. Other runs are ahead of it. It starts by itself.`
  const ended = whenWords(run.ended_at ?? run.created_at, zone, now)
  if (run.state === 'cancelled')
    return `${sentence(which)}. It stopped ${ended} with ${partsWords(progress, progress.cancelled)} not loaded.`
  if (run.state === 'worked')
    return `${sentence(which)}. All of it was loaded ${ended}.`
  return `${sentence(which)}. It ended ${ended}${run.reason ? `. ${sentence(run.reason)}` : ''}.`
}

function facts(load: Backfill, zone: string): Array<Fact> {
  const { env, run, progress, parts, launched_by, observed_at: now } = load
  // Between two of them it is on the next one.
  const on =
    parts.find(({ partition }) => partition === progress.current) ??
    parts.find(({ state }) => state === 'waiting')
  const going = isGoing(run)
  return [
    [
      'Loaded',
      <>
        {number(progress.worked)} of {partsWords(progress)}
        {progress.failed ? (
          <span className="text-bad-text">
            , {number(progress.failed)} failed
          </span>
        ) : null}
      </>,
    ],
    going
      ? [
          'On now',
          on?.run_id ? (
            <Link
              to="/runs/$runId"
              params={{ runId: on.run_id }}
              search={{ env }}
            >
              {partName(on.partition)}
            </Link>
          ) : run.state === 'waiting' ? (
            'Waiting for its turn'
          ) : on ? (
            partName(on.partition)
          ) : (
            'The tables built once'
          ),
        ]
      : progress.cancelled
        ? ['Not loaded', partsWords(progress, progress.cancelled)]
        : ['Team', run.teams.length ? listed(run.teams.map(teamName)) : 'None'],
    going
      ? [
          'Time left',
          load.stopping
            ? 'Being stopped'
            : sentence(leftWords(progress)) || 'Not known yet',
        ]
      : [
          'Took',
          run.duration_seconds === null
            ? 'Not known'
            : span(run.duration_seconds),
        ],
    [
      'Asked for',
      `${moment(run.created_at, zone, now)}${askedBy(launched_by)}`,
    ],
  ]
}

const monthName = (month: string) =>
  new Date(`${month}-01`).toLocaleDateString('en-GB', {
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })

/** Days go in a row for each month, each where it is in it. Others follow each other. */
function rowsOf({ progress, parts }: Backfill, hrefOf: (id: string) => string) {
  const markOf = ({
    partition,
    state,
    run_id,
    reason,
  }: Backfill['parts'][number]): PartMark => ({
    key: partition,
    tone:
      state === 'waiting' || state === 'cancelled' ? 'none' : stateMark[state],
    says: `${partName(partition)}: ${reason ?? stateLabel[state].toLowerCase()}`,
    href: run_id ? hrefOf(run_id) : undefined,
  })
  if (partKind(progress) !== 'day')
    return [{ key: 'all', marks: parts.map(markOf) }]
  const months = new Map<string, Backfill['parts']>()
  for (const part of parts) {
    const month = part.partition.slice(0, 7)
    months.set(month, [...(months.get(month) ?? []), part])
  }
  return [...months].map(([month, days]): PartRow => {
    const places: Array<PartMark | null> = Array.from(
      { length: 31 },
      () => null,
    )
    for (const part of days)
      places[Number(part.partition.slice(8)) - 1] = markOf(part)
    return { key: month, label: monthName(month), marks: places }
  })
}

function Days({ load }: { load: Backfill }) {
  const router = useRouter()
  const { env, progress } = load
  const kind = partKind(progress)
  const hrefOf = (runId: string) =>
    router.buildLocation({
      to: '/runs/$runId',
      params: { runId },
      search: { env },
    }).href
  return (
    <Block title={sentence(`${kind}s`)}>
      <PartGrid
        label={`Each ${kind} of the load`}
        rows={rowsOf(load, hrefOf)}
        onOpen={(href) => void router.navigate({ href })}
      />
    </Block>
  )
}

const shownTables = 8

function Rest({ env, rest }: { env: Env; rest: Backfill['rest'] }) {
  const [all, setAll] = React.useState(false)
  const shown = all ? rest : rest.slice(0, shownTables)
  return (
    <>
      <Lines label="Built once, and not for each day" lined>
        {shown.map(({ asset_id, state, run_id }) => (
          <Line
            key={asset_id}
            mark={<StateMark tone={stateMark[state]} />}
            aside={stateLabel[state]}
          >
            <Link
              to="/runs/$runId"
              params={{ runId: run_id }}
              search={{ env }}
              title={asset_id}
              className="font-mono text-[12.5px] text-foreground hover:text-link"
            >
              {tableName(asset_id)}
            </Link>
          </Line>
        ))}
      </Lines>
      {rest.length > shownTables ? (
        <Button
          variant="link"
          className="px-3 py-1.5"
          onClick={() => setAll((before) => !before)}
        >
          {all ? 'Show fewer' : `Show all ${number(rest.length)}`}
        </Button>
      ) : null}
    </>
  )
}

function StopButton({ load: { env, run, progress } }: { load: Backfill }) {
  const router = useRouter()
  const [open, setOpen] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const waiting = progress.waiting + progress.running
  async function stop() {
    setBusy(true)
    setError(undefined)
    try {
      const key = crypto.randomUUID()
      // Hundreds of runs can take more than one request.
      for (let left = Infinity; left > 0;) {
        const answer = await cancelBackfill({
          data: {
            env,
            backfill_id: progress.id,
            idempotency_key: key,
            confirmed: true,
          },
        })
        if (answer.problem) throw new Error(answer.problem)
        if (!answer.stopped && answer.left >= left)
          throw new Error(
            `${counted(answer.left, 'run')} could not be stopped yet. Try again.`,
          )
        left = answer.left
      }
      setOpen(false)
      await router.invalidate()
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'It could not be stopped.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <ActionButton
        // Whoever may cancel one of its runs may stop all of it.
        operation="v1_run_cancel"
        actionContext={{ run_id: run.run_id }}
        variant="outline"
        onClick={() => setOpen(true)}
      >
        Stop the load
      </ActionButton>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[440px]">
          <DialogHeader>
            <DialogTitle className="text-[13px] font-medium">
              Stop this load?
            </DialogTitle>
          </DialogHeader>
          <DialogBody className="flex flex-col gap-2 text-[13px]">
            <p className="m-0">
              {partsWords(progress, waiting)} {are(waiting, 'has', 'have')} not
              been loaded yet. What is already loaded stays as it is, and you
              can load the rest later.
            </p>
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Keep it going
            </Button>
            <Button
              variant="destructive"
              disabled={busy}
              onClick={() => void stop()}
            >
              {busy ? 'Stopping…' : 'Stop the load'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

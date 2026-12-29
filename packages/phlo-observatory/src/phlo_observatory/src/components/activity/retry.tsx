/** Starts failed runs again: one, or everything a reason stopped. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { RotateCwIcon } from 'lucide-react'
import {
  getRunPage,
  retriedTogether,
  retryReason,
} from '@/lib/data/api/activity'
import { retryRun } from '@/lib/data/api/pipelines'
import { lookAtWork } from '@/lib/use-work'
import { counted, number } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { Said } from '@/components/ui/notice'
import { Fold } from '@/components/ui/fold'
import type { Env } from '@/lib/data/types'

/** The same key until a request is known to have arrived, so asking twice starts one run. */
function operationKey(name: string) {
  const known = sessionStorage.getItem(name)
  if (known) return known
  const key = crypto.randomUUID()
  sessionStorage.setItem(name, key)
  return key
}

const message = (error: unknown) =>
  error instanceof Error ? error.message : 'It could not be started again.'

async function startAgain(
  env: Env,
  runId: string,
  status: 'FAILURE' | 'CANCELED' = 'FAILURE',
) {
  const name = `phlo:retry:${env}:${runId}`
  const { run_id } = await retryRun({
    data: {
      env,
      run_id: runId,
      expected_status: status,
      idempotency_key: operationKey(name),
      confirmed: true,
    },
  })
  sessionStorage.removeItem(name)
  return run_id
}

/** "Run it again" for one run. It opens the new run, unless something here follows that one. */
export function RetryRunButton({
  env,
  runId,
  status,
  size,
  onStarted,
}: {
  env: Env
  runId: string
  status: 'FAILURE' | 'CANCELED'
  size?: React.ComponentProps<typeof ActionButton>['size']
  onStarted?: () => void
}) {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  async function retry() {
    setBusy(true)
    setError(undefined)
    try {
      const started = await startAgain(env, runId, status)
      lookAtWork()
      if (onStarted) onStarted()
      else
        await router.navigate({
          to: '/runs/$runId',
          params: { runId: started },
          search: { env },
        })
    } catch (caught) {
      setError(message(caught))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-col items-start gap-2">
      <ActionButton
        operation="v1_run_retry"
        actionContext={{ run_id: runId }}
        size={size}
        disabled={busy}
        onClick={() => void retry()}
      >
        <RotateCwIcon /> {busy ? 'Starting…' : 'Run it again'}
      </ActionButton>
      {error ? <Said tone="bad">{error}</Said> : null}
    </div>
  )
}

type Trial =
  | { step: 'ready' }
  | { step: 'starting' }
  | { step: 'running' | 'worked' | 'failed'; runId: string }

type Rest =
  | { step: 'ready' }
  | { step: 'starting'; done: number; total: number }
  | { step: 'started'; count: number; problems: Array<string> }

const secondsBetweenLooks = 2

/** Wait for a run to end. Resolves to whether it worked, or null when no longer wanted. */
async function outcome(env: Env, id: string, wanted: () => boolean) {
  while (wanted()) {
    const { story } = await getRunPage({ data: { env, id } })
    if (story.run.state === 'worked') return true
    if (story.run.state === 'failed' || story.run.state === 'cancelled')
      return false
    await new Promise((resolve) =>
      window.setTimeout(resolve, secondsBetweenLooks * 1000),
    )
  }
  return null
}

type Asked = {
  env: Env
  reasonId: string
  runIds: Array<string>
  /** What to call a run: the table or job it is for. */
  nameOf: (runId: string) => string
}

export function useRetries({ env, reasonId, runIds, nameOf }: Asked) {
  const router = useRouter()
  const [trial, setTrial] = React.useState<Trial>({ step: 'ready' })
  const [rest, setRest] = React.useState<Rest>({ step: 'ready' })
  const [error, setError] = React.useState<string>()
  // The runs and their names as they were when someone began. The page is read
  // again meanwhile, and then lists the newer runs.
  const [begun, setBegun] = React.useState<Map<string, string>>()
  const mounted = React.useRef(true)
  React.useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const names = begun ?? new Map(runIds.map((id) => [id, nameOf(id)]))

  async function tryOne(first: string) {
    setBegun(names)
    setError(undefined)
    setTrial({ step: 'starting' })
    try {
      const started = await startAgain(env, first)
      setTrial({ step: 'running', runId: started })
      const worked = await outcome(env, started, () => mounted.current)
      if (worked === null) return
      setTrial({ step: worked ? 'worked' : 'failed', runId: started })
      void router.invalidate()
    } catch (caught) {
      setError(message(caught))
      setTrial({ step: 'ready' })
    }
  }

  async function runAll(remaining: Array<string>) {
    setBegun(names)
    setError(undefined)
    const problems: Array<string> = []
    let count = 0
    try {
      for (let done = 0; done < remaining.length; done += retriedTogether) {
        setRest({ step: 'starting', done, total: remaining.length })
        const some = remaining.slice(done, done + retriedTogether)
        const key = `phlo:retry:${env}:${reasonId}:${some[0]}:${some.length}`
        const { items } = await retryReason({
          data: {
            env,
            reason_id: reasonId,
            run_ids: some,
            idempotency_key: operationKey(key),
            confirmed: true,
          },
        })
        sessionStorage.removeItem(key)
        count += items.filter((item) => item.new_run_id).length
        for (const item of items)
          if (!item.new_run_id)
            problems.push(
              `${names.get(item.run_id)}: ${item.problem ?? 'not started'}`,
            )
      }
      setRest({ step: 'started', count, problems })
      void router.invalidate()
    } catch (caught) {
      setError(
        `${message(caught)}${count ? ` ${counted(count, 'run')} had already been started.` : ''}`,
      )
      setRest({ step: 'ready' })
    }
  }
  return { names, trial, rest, error, tryOne, runAll }
}

export type Retries = ReturnType<typeof useRetries>

/**
 * Tries one run before the rest. When a source is still broken, one more
 * failure says so just as well as hundreds do.
 */
export function RetryButtons({
  retries,
  one = 'Run it again',
  every,
}: {
  retries: Retries
  /** What the button says when it is about one run. */
  one?: string
  /** And what the one for all of them says. */
  every?: string
}) {
  const { names, trial, rest, tryOne, runAll } = retries
  const ids = [...names.keys()]
  const [tried] = names
  if (!tried) return null
  const [first, name] = tried
  const others = ids.slice(1)
  const worked = trial.step === 'worked'
  const trying = trial.step === 'starting' || trial.step === 'running'
  const remaining = worked ? others : ids
  const context = { run_id: first }
  const showRest =
    rest.step !== 'started' && remaining.length > (worked ? 0 : 1)
  return (
    <>
      {showRest ? (
        <ActionButton
          operation="v1_run_retry"
          actionContext={context}
          variant={worked ? 'default' : 'outline'}
          disabled={trying || rest.step === 'starting'}
          onClick={() => void runAll(remaining)}
        >
          {rest.step === 'starting'
            ? `Starting ${number(rest.done)} of ${number(rest.total)}…`
            : restLabel(remaining.length, worked, every)}
        </ActionButton>
      ) : null}
      {!worked && rest.step === 'ready' ? (
        <ActionButton
          operation="v1_run_retry"
          actionContext={context}
          disabled={trying}
          onClick={() => void tryOne(first)}
        >
          <RotateCwIcon />
          {trying ? `Trying ${name}…` : tryLabel(ids.length, trial, one)}
        </ActionButton>
      ) : null}
    </>
  )
}

/** How far starting them again is. Nothing until someone asks for it. */
export function RetryProgress({
  env,
  retries,
}: {
  env: Env
  retries: Retries
}) {
  const { names, trial, rest, error } = retries
  const [name = ''] = names.values()
  if (trial.step === 'ready' && rest.step === 'ready' && !error) return null
  return (
    <div className="flex shrink-0 flex-col gap-1 border-b border-line bg-info-soft px-3 py-1.5 empty:hidden">
      <Progress env={env} name={name} trial={trial} rest={rest} />
      {rest.step === 'started' ? <NotStarted problems={rest.problems} /> : null}
      {error ? <Said tone="bad">{error}</Said> : null}
    </div>
  )
}

function Progress({
  env,
  name,
  trial,
  rest,
}: {
  env: Env
  name: string
  trial: Trial
  rest: Rest
}) {
  return (
    <div role="status" className="text-[13px] text-text-2 empty:hidden">
      {'runId' in trial ? (
        <p className="m-0">
          {trialSays[trial.step](name)}{' '}
          <Link
            to="/runs/$runId"
            params={{ runId: trial.runId }}
            search={{ env }}
          >
            Open the run
          </Link>
        </p>
      ) : null}
      {rest.step === 'started' ? (
        <p className="m-0">
          {rest.count
            ? `${counted(rest.count, 'run')} started. They run a few at a time.`
            : 'None were started.'}
        </p>
      ) : null}
    </div>
  )
}

const trialSays = {
  running: (name: string) => `${name} is running.`,
  worked: (name: string) => `${name} worked.`,
  failed: (name: string) => `${name} failed again.`,
}

const restLabel = (runs: number, worked: boolean, every?: string) =>
  worked
    ? `Run the other ${number(runs)}`
    : (every ?? `Run all ${number(runs)}`)

function tryLabel(runs: number, trial: Trial, one: string) {
  if (runs === 1) return one
  return trial.step === 'failed' ? 'Try one again' : 'Try one first'
}

function NotStarted({ problems }: { problems: Array<string> }) {
  if (!problems.length) return null
  return (
    <Fold title={<>{counted(problems.length, 'run')} could not be started</>}>
      <ul className="mt-1 max-h-40 overflow-y-auto pl-5">
        {problems.map((problem) => (
          <li key={problem}>{problem}</li>
        ))}
      </ul>
    </Fold>
  )
}

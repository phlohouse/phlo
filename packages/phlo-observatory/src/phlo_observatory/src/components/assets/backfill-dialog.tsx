/** Collects and validates an asset backfill request. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { useJobName } from '@/components/pipelines/job-name'
import { errorWords } from '@/lib/words'
import { backfillAsset } from '@/lib/data/api/assets'
import { Mono } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Segmented } from '@/components/ui/toggle-group'
import { Said } from '@/components/ui/notice'
import { lookAtWork } from '@/lib/use-work'
import { MaterializeDialog } from './materialize-dialog'
import type { Env } from '@/lib/data/types'

type State =
  | { kind: 'idle' }
  | { kind: 'pending' }
  | { kind: 'failed'; message: string }
  | {
      kind: 'incomplete'
      message?: string
      runs: Array<string>
    }

type Selection = 'explicit' | 'latest' | 'all'
const selections = [
  { value: 'explicit', label: 'The ones I name' },
  { value: 'latest', label: 'The newest' },
  { value: 'all', label: 'All of them' },
] satisfies Array<{ value: Selection; label: string }>

type BackfillDialogProps = {
  open: boolean
  onClose: () => void
  assetId: string
  env: Env
  jobs: Array<string>
  /** Told which runs were started. */
  onStarted?: (runs: Array<string>) => void
}

export function BackfillDialog(props: BackfillDialogProps) {
  const [explicit, setExplicit] = React.useState(false)
  if (explicit)
    return (
      <NamedPartsDialog
        {...props}
        onClose={() => {
          setExplicit(false)
          props.onClose()
        }}
      />
    )
  return (
    <MaterializeDialog
      {...props}
      modes={['latest', 'backfill']}
      initialMode="backfill"
      onExplicitPartitions={() => setExplicit(true)}
    />
  )
}

function NamedPartsDialog({
  open,
  onClose,
  assetId,
  env,
  jobs,
  onStarted,
}: BackfillDialogProps) {
  const [job, setJob] = React.useState(jobs[0] ?? '')
  const [selection, setSelection] = React.useState<Selection>('explicit')
  const [text, setText] = React.useState('')
  const [confirmed, setConfirmed] = React.useState(false)
  const [state, setState] = React.useState<State>({ kind: 'idle' })
  const key = React.useRef<string | null>(null)
  const submitting = React.useRef(false)
  const storageKey = `phlo:backfill:${env}:${assetId}:${job}:${selection}:${text}`
  const partitions = text
    .split(/[\n,]/)
    .map((value) => value.trim())
    .filter(Boolean)
  const valid =
    confirmed &&
    Boolean(job) &&
    (selection !== 'explicit' || partitions.length > 0)
  const again = () => {
    sessionStorage.removeItem(storageKey)
    key.current = null
    setConfirmed(false)
    setState({ kind: 'idle' })
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (submitting.current || state.kind === 'incomplete' || !valid) return
    submitting.current = true
    setState({ kind: 'pending' })
    try {
      key.current ??= sessionStorage.getItem(storageKey) ?? crypto.randomUUID()
      sessionStorage.setItem(storageKey, key.current)
      const { result } = await backfillAsset({
        data: {
          env,
          id: assetId,
          job_name: job,
          selection,
          partitions,
          idempotency_key: key.current,
          confirmed: true,
        },
      })
      const runs = result.details?.run_ids ?? []
      if (result.accepted) {
        // The bar at the bottom follows it from here.
        onStarted?.(runs)
        lookAtWork()
        again()
        onClose()
      } else
        setState({
          kind: 'incomplete',
          message: result.message ?? undefined,
          runs,
        })
    } catch (error) {
      setState({ kind: 'failed', message: errorWords(error) })
    } finally {
      submitting.current = false
    }
  }
  const nameOf = useJobName()
  const locked = key.current !== null || state.kind === 'pending'
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!value && state.kind !== 'pending') onClose()
      }}
    >
      <DialogContent>
        <form
          onSubmit={(event) => void submit(event)}
          className="flex min-h-0 flex-col"
        >
          <DialogHeader className="shrink-0">
            <DialogTitle>Load older days</DialogTitle>
            <DialogDescription>
              <Mono>{assetId}</Mono> · {env}
            </DialogDescription>
          </DialogHeader>
          <DialogBody>
            {state.kind === 'incomplete' ? (
              <Outcome state={state} env={env} onAgain={again} />
            ) : (
              <>
                {jobs.length > 1 ? (
                  <Field>
                    <FieldLabel htmlFor="bf-job">How to run it</FieldLabel>
                    <Select
                      id="bf-job"
                      value={job}
                      disabled={locked}
                      onValueChange={setJob}
                      options={jobs.map((name) => ({
                        value: name,
                        label: nameOf(name),
                      }))}
                    />
                  </Field>
                ) : null}
                <Field>
                  <FieldLabel>Which days or parts</FieldLabel>
                  <Segmented
                    aria-label="Which days or parts"
                    value={selection}
                    onValueChange={(value) => {
                      if (!locked) setSelection(value)
                    }}
                    className="self-start"
                    options={selections}
                  />
                </Field>
                {selection === 'explicit' ? (
                  <Field>
                    <FieldLabel htmlFor="bf-parts">Their names</FieldLabel>
                    <Textarea
                      id="bf-parts"
                      required
                      value={text}
                      disabled={locked}
                      onChange={(event) => setText(event.target.value)}
                      rows={4}
                      placeholder="2026-01-31"
                      className="font-mono text-[13px]"
                    />
                    <FieldDescription>
                      One on each line, or with commas between them, at most
                      500.
                    </FieldDescription>
                  </Field>
                ) : null}
                <CheckLine
                  checked={confirmed}
                  disabled={locked}
                  onCheckedChange={setConfirmed}
                >
                  Yes, change {env}.
                </CheckLine>
              </>
            )}
            {state.kind === 'failed' ? (
              <Said tone="bad" as="div">
                {state.message} Trying again never runs it twice.{' '}
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    key.current = null
                    setConfirmed(false)
                    setState({ kind: 'idle' })
                  }}
                >
                  Change something
                </Button>
              </Said>
            ) : null}
          </DialogBody>
          <DialogFooter className="shrink-0 flex-wrap">
            <Button
              type="button"
              variant="outline"
              disabled={state.kind === 'pending'}
              onClick={onClose}
              size="lg"
              className="ml-auto h-10 bg-card sm:h-9"
            >
              Close
            </Button>
            <Button
              type="submit"
              size="lg"
              className="h-10 sm:h-9"
              disabled={
                !valid ||
                state.kind === 'pending' ||
                state.kind === 'incomplete'
              }
            >
              {state.kind === 'pending'
                ? 'Starting…'
                : state.kind === 'failed'
                  ? 'Try again'
                  : 'Load these days'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** A few runs by name; with more, all of them are on Runs. */
const LINKS = 5

function Outcome({
  state,
  env,
  onAgain,
}: {
  state: Extract<State, { kind: 'incomplete' }>
  env: Env
  onAgain: () => void
}) {
  const shown = state.runs.slice(0, LINKS)
  return (
    <Said tone="bad" as="div" className="flex flex-col gap-2">
      {state.message ?? 'It did not start.'}
      {shown.map((run) => (
        <Link
          key={run}
          to="/runs/$runId"
          params={{ runId: run }}
          search={{ env }}
        >
          See the run {run.slice(0, 8)}
        </Link>
      ))}
      {state.runs.length > shown.length || !shown.length ? (
        <Link to="/runs" search={{ env }}>
          See all runs
        </Link>
      ) : null}
      <Button type="button" variant="outline" onClick={onAgain}>
        Load other days
      </Button>
    </Said>
  )
}

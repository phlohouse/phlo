/** Plans and submits environment-pinned asset operations through their owner. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  getMaterializationEstimate,
  materializationInputSchema,
  materializeAsset,
} from '@/lib/data/api/assets'
import { createBranch, getBranchesPage } from '@/lib/data/api/branches'
import { NewBranchDialog } from '@/components/branches/new-branch-dialog'
import { ActionButton } from '@/components/phlo/action-button'
import { CheckLine, OptionCard, RadioGroup } from '@/components/ui/checkbox'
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
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Segmented } from '@/components/ui/toggle-group'
import { FactGrid } from '@/components/ui/facts'
import { listed, number } from '@/lib/words'
import { Mono } from '@/components/phlo/status'
import { Said } from '@/components/ui/notice'
import { JobName, useJobName } from '@/components/pipelines/job-name'
import { lookAtWork } from '@/lib/use-work'
import type { BranchRef } from '@/lib/data/api/branches'
import type {
  MaterializationEstimate,
  MaterializationInput,
} from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

type State =
  | { kind: 'idle' }
  | { kind: 'pending' }
  | { kind: 'failed'; message: string }
  /** Some of its runs did not start. */
  | {
      kind: 'incomplete'
      response: Awaited<ReturnType<typeof materializeAsset>>
    }
type EstimateState =
  | { kind: 'idle' }
  | { kind: 'pending'; intent: string }
  | { kind: 'failed'; intent: string; message: string }
  | { kind: 'ready'; intent: string; value: MaterializationEstimate }

type MaterializeDialogProps = {
  open: boolean
  onClose: () => void
  assetId: string
  env: Env
  jobs: Array<string>
  modes: Array<MaterializationInput['mode']>
  initialMode?: MaterializationInput['mode']
  /** The places an exported file goes to. Undefined for a table. */
  sendsTo?: Array<string>
  onExplicitPartitions?: () => void
  /** Told which runs were started. */
  onStarted?: (runs: Array<string>) => void
}

/** What the dialog calls the thing it runs, and what it does with it. */
function wordsFor(sendsTo: MaterializeDialogProps['sendsTo']) {
  if (!sendsTo)
    return {
      itself: 'The table by itself',
      hint: 'Choose a job when the table needs that job’s settings.',
      now: 'Update now',
      again: 'Update it again',
      on: 'Goes to',
      orRows: ' or how many rows come in',
    }
  const file = {
    itself: 'The file by itself',
    hint: 'Choose a job when the file needs that job’s settings.',
    on: 'Made from the data on',
    orRows: '',
  }
  return sendsTo.length
    ? { ...file, now: 'Send now', again: 'Send it again' }
    : { ...file, now: 'Write it now', again: 'Write it again' }
}
type Words = ReturnType<typeof wordsFor>

function confirmedPlan(
  inputValid: boolean,
  ready: MaterializationEstimate | null,
  confirmed: boolean,
  mode: MaterializationInput['mode'],
  destructive: string,
  assetId: string,
) {
  return (
    inputValid &&
    Boolean(ready?.plan_hash) &&
    confirmed &&
    (mode !== 'full' || destructive === assetId)
  )
}

/**
 * An update goes to the live tables, as a schedule's does, also when someone has left a
 * branch lying about. Building a table again from the start goes to a branch first.
 */
function targetOf(
  chosen: string,
  refs: Array<BranchRef>,
  mode: MaterializationInput['mode'],
): string {
  const live = refs.find((ref) => ref.protected)
  const branch = refs.find((ref) => !ref.protected)
  const usual = mode === 'full' ? (branch ?? live) : (live ?? branch)
  return chosen || (usual?.name ?? '')
}

function useMaterialization({
  open,
  assetId,
  env,
  initialMode = 'latest',
  sendsTo,
  onStarted,
  onClose,
}: MaterializeDialogProps) {
  const [job, setJob] = React.useState('')
  const [mode, setMode] = React.useState(initialMode)
  const [from, setFrom] = React.useState('')
  const [to, setTo] = React.useState('')
  const [refs, setRefs] = React.useState<Array<BranchRef>>([])
  const [refError, setRefError] = React.useState<string | null>(null)
  // The table store has no branches: runs write to the live tables.
  const [noBranches, setNoBranches] = React.useState(false)
  const [chosenTarget, setTarget] = React.useState('')
  const target = targetOf(chosenTarget, refs, mode)
  const [rebuild, setRebuild] = React.useState(!sendsTo)
  const [confirmed, setConfirmed] = React.useState(false)
  const [destructive, setDestructive] = React.useState('')
  const [state, setState] = React.useState<State>({ kind: 'idle' })
  const [branchOpen, setBranchOpen] = React.useState(false)
  const [branchBusy, setBranchBusy] = React.useState(false)
  const [branchError, setBranchError] = React.useState<string>()
  const branchRequest = React.useRef<{ intent: string; key: string } | null>(
    null,
  )
  const creatingBranch = React.useRef(false)
  const [refRevision, setRefRevision] = React.useState(0)
  const [autoPlanTarget, setAutoPlanTarget] = React.useState<string | null>(
    null,
  )
  const [estimate, setEstimate] = React.useState<EstimateState>({
    kind: 'idle',
  })
  const key = React.useRef<string | null>(null)
  const submitting = React.useRef(false)
  React.useEffect(() => {
    if (open) setMode(initialMode)
  }, [initialMode, open])
  React.useEffect(() => {
    if (!open) return
    let active = true
    void getBranchesPage({ data: { env } })
      .then((page) => {
        if (!active) return
        setRefs(page.branches)
        setNoBranches(page.branches.length === 0)
        setRefError(null)
      })
      .catch((error: unknown) => {
        if (active)
          setRefError(
            error instanceof Error
              ? error.message
              : 'The branches could not be read.',
          )
      })
    return () => {
      active = false
    }
  }, [open, env])
  const input = materializationInputSchema.safeParse({
    env,
    id: assetId,
    job_name: job || undefined,
    mode,
    write_ref: target || undefined,
    rebuild_downstream: rebuild,
    ...(mode === 'backfill'
      ? {
          from_time: from ? `${from}:00Z` : undefined,
          to_time: to ? `${to}:00Z` : undefined,
        }
      : {}),
  })
  const intent = JSON.stringify([
    input.success ? input.data : { job, mode, target, rebuild, from, to },
    refRevision,
  ])
  const intentRef = React.useRef(intent)
  intentRef.current = intent
  const ready =
    estimate.kind === 'ready' && estimate.intent === intent
      ? estimate.value
      : null
  const locked =
    branchBusy ||
    key.current !== null ||
    state.kind === 'pending' ||
    state.kind === 'incomplete'
  const confirmationIntent = React.useRef(intent)
  React.useEffect(() => {
    if (confirmationIntent.current !== intent) {
      confirmationIntent.current = intent
      setConfirmed(false)
      setDestructive('')
    }
  }, [intent])
  const storageKey = `phlo:materialize:${env}:${assetId}:${ready?.plan_hash ?? ''}`
  async function refreshEstimate() {
    if (!input.success || !(target || noBranches)) return
    setConfirmed(false)
    setDestructive('')
    setEstimate({ kind: 'pending', intent })
    try {
      const value = await getMaterializationEstimate({ data: input.data })
      if (intentRef.current === intent)
        setEstimate({ kind: 'ready', intent, value })
    } catch (error) {
      if (intentRef.current === intent)
        setEstimate({
          kind: 'failed',
          intent,
          message:
            error instanceof Error
              ? error.message
              : 'phlo could not work out what will run.',
        })
    }
  }
  React.useEffect(() => {
    if (autoPlanTarget !== target || !input.success) return
    setAutoPlanTarget(null)
    void refreshEstimate()
  })
  async function addBranch(name: string, fromRef: string) {
    if (creatingBranch.current || locked) return
    creatingBranch.current = true
    setBranchBusy(true)
    setBranchError(undefined)
    setConfirmed(false)
    setDestructive('')
    setEstimate({ kind: 'idle' })
    setRefRevision((value) => value + 1)
    try {
      const branchIntent = JSON.stringify({ env, name, fromRef })
      if (branchRequest.current?.intent !== branchIntent)
        branchRequest.current = {
          intent: branchIntent,
          key: crypto.randomUUID(),
        }
      const result = await createBranch({
        data: {
          env,
          name,
          fromRef,
          confirmed: true,
          idempotencyKey: branchRequest.current.key,
        },
      })
      if (result.status !== 'succeeded')
        throw new Error(
          'Branch creation was rejected or conflicted. Refresh the source and retry.',
        )
      const page = await getBranchesPage({ data: { env } })
      const created = page.branches.find((ref) => ref.name === result.branch)
      if (!created)
        throw new Error(
          'The created branch is not visible yet. Retry to reload references.',
        )
      setRefs(page.branches)
      setRefError(null)
      setTarget(created.name)
      setRefRevision((value) => value + 1)
      setAutoPlanTarget(created.name)
      setBranchOpen(false)
      branchRequest.current = null
    } catch (error) {
      setBranchError(
        error instanceof Error ? error.message : 'Branch creation failed.',
      )
    } finally {
      creatingBranch.current = false
      setBranchBusy(false)
    }
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (
      submitting.current ||
      state.kind === 'incomplete' ||
      !input.success ||
      !ready?.plan_hash ||
      !confirmed ||
      (mode === 'full' && destructive !== assetId)
    )
      return
    submitting.current = true
    setState({ kind: 'pending' })
    try {
      key.current ??= sessionStorage.getItem(storageKey) ?? crypto.randomUUID()
      sessionStorage.setItem(storageKey, key.current)
      const response = await materializeAsset({
        data: {
          ...input.data,
          plan_hash: ready.plan_hash,
          idempotency_key: key.current,
          confirmed: true,
        },
      })
      onStarted?.(response.result.run_ids)
      if (response.result.accepted) {
        // The bar at the bottom follows it from here.
        lookAtWork()
        reset(true)
        onClose()
      } else setState({ kind: 'incomplete', response })
    } catch (error) {
      setState({
        kind: 'failed',
        message:
          error instanceof Error ? error.message : 'It could not be started.',
      })
    } finally {
      submitting.current = false
    }
  }
  function reset(removeKey: boolean) {
    if (removeKey) sessionStorage.removeItem(storageKey)
    key.current = null
    setConfirmed(false)
    setDestructive('')
    setEstimate({ kind: 'idle' })
    setState({ kind: 'idle' })
  }
  return {
    job,
    setJob,
    mode,
    setMode,
    from,
    setFrom,
    to,
    setTo,
    refs,
    refError,
    noBranches,
    target,
    setTarget,
    rebuild,
    setRebuild,
    confirmed,
    setConfirmed,
    destructive,
    setDestructive,
    state,
    branchOpen,
    setBranchOpen,
    branchBusy,
    branchError,
    addBranch,
    estimate,
    ready,
    locked,
    intent,
    inputValid: input.success,
    canSubmit: confirmedPlan(
      input.success,
      ready,
      confirmed,
      mode,
      destructive,
      assetId,
    ),
    refreshEstimate,
    submit,
    reset,
  }
}

type Materialization = ReturnType<typeof useMaterialization>

function LoadingFields({
  operation: op,
  jobs,
  modes,
  words,
  onExplicitPartitions,
}: {
  operation: Materialization
  words: Words
  jobs: Array<string>
  modes: MaterializeDialogProps['modes']
  onExplicitPartitions?: () => void
}) {
  const nameOf = useJobName()
  const namedJobs = jobs.filter((name) => !name.startsWith('__ASSET_JOB'))
  return (
    <>
      {namedJobs.length ? (
        <Field>
          <FieldLabel htmlFor="mz-job">How to run it</FieldLabel>
          {op.locked ? (
            <Mono>
              <HowItRuns job={op.job} words={words} />
            </Mono>
          ) : (
            <Select
              id="mz-job"
              value={op.job}
              onValueChange={op.setJob}
              options={[
                { value: '', label: words.itself },
                ...namedJobs.map((name) => ({
                  value: name,
                  label: nameOf(name),
                })),
              ]}
            />
          )}
          <FieldDescription>{words.hint}</FieldDescription>
        </Field>
      ) : null}
      {modes.length > 1 ? (
        <div className="flex flex-col gap-1.5">
          <span id="mz-mode" className="text-[13.5px] font-medium">
            What to load
          </span>
          <RadioGroup
            aria-labelledby="mz-mode"
            value={op.mode}
            disabled={op.locked}
            onValueChange={(value) => {
              if (
                value === 'latest' ||
                value === 'backfill' ||
                value === 'full'
              )
                op.setMode(value)
            }}
            className="flex-col flex-nowrap"
          >
            <OptionCard
              value="latest"
              title="What’s new"
              hint="Loads the newest day, or whatever its source has added since the last load."
            />
            {modes.includes('backfill') ? (
              <OptionCard
                value="backfill"
                title="Some older days"
                hint="Loads the days you choose again."
              />
            ) : null}
            {modes.includes('full') ? (
              <OptionCard
                value="full"
                title="Everything again"
                hint={`Builds the whole table from the start${op.noBranches ? '' : ', on a branch'}.`}
              />
            ) : null}
          </RadioGroup>
        </div>
      ) : null}
      {op.mode === 'backfill' ? (
        <>
          <div className="grid grid-cols-1 gap-3 @min-[40rem]/page:grid-cols-2">
            <Field>
              <FieldLabel htmlFor="mz-from">From (UTC)</FieldLabel>
              <Input
                id="mz-from"
                type="datetime-local"
                required
                disabled={op.locked}
                value={op.from}
                onChange={(event) => op.setFrom(event.target.value)}
                className="min-w-0 font-mono text-[13.5px]"
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="mz-to">
                Up to, not including (UTC)
              </FieldLabel>
              <Input
                id="mz-to"
                type="datetime-local"
                required
                disabled={op.locked}
                value={op.to}
                onChange={(event) => op.setTo(event.target.value)}
                className="min-w-0 font-mono text-[13.5px]"
              />
            </Field>
          </div>
          {onExplicitPartitions ? (
            <ActionButton
              type="button"
              variant="outline"
              disabled={op.locked}
              onClick={onExplicitPartitions}
            >
              Name the days or parts yourself
            </ActionButton>
          ) : null}
        </>
      ) : null}
    </>
  )
}

function WriteTargetField({
  operation: op,
  file,
}: {
  operation: Materialization
  file: boolean
}) {
  // The page of an exported file says where that goes.
  if (op.noBranches)
    return file ? null : (
      <div className="flex flex-col gap-1.5">
        <span className="text-[13.5px] font-medium">Where it goes</span>
        <p className="m-0 text-[12.5px] leading-snug text-muted-foreground">
          The table everyone sees.
        </p>
      </div>
    )
  return (
    <div className="flex flex-col gap-1.5">
      <span id="mz-target" className="text-[13.5px] font-medium">
        {file ? 'Which data it is made from' : 'Where it goes'}
      </span>
      {op.locked ? (
        <Mono>{op.target}</Mono>
      ) : op.refs.length <= 3 ? (
        <Segmented
          aria-label={file ? 'Made from the branch' : 'Write to'}
          value={op.target}
          onValueChange={op.setTarget}
          className="self-start max-w-full flex-wrap"
          options={op.refs.map((ref) => ({
            value: ref.name,
            label: <Mono className="text-[12.5px]">{ref.name}</Mono>,
          }))}
        />
      ) : (
        <Select
          aria-label={file ? 'Made from the branch' : 'Write to'}
          value={op.target}
          onValueChange={op.setTarget}
          options={op.refs.map((ref) => ({ value: ref.name, label: ref.name }))}
        />
      )}
      <ActionButton
        type="button"
        variant="outline"
        disabled={op.locked || !op.refs.length}
        onClick={() => op.setBranchOpen(true)}
        className="self-start"
      >
        Make a branch to try it on
      </ActionButton>
      {file ? null : (
        <p className="m-0 text-[12.5px] leading-snug text-muted-foreground">
          On a branch, nobody’s reports use it until you merge it.
        </p>
      )}
      {op.refError ? <Said tone="bad">{op.refError}</Said> : null}
    </div>
  )
}

const HowItRuns = ({ job, words }: { job: string | null; words: Words }) =>
  job ? <JobName id={job} /> : words.itself

function EstimatePanel({
  operation: op,
  words,
}: {
  operation: Materialization
  words: Words
}) {
  const pending =
    op.estimate.kind === 'pending' && op.estimate.intent === op.intent
  return (
    <>
      {op.ready ? (
        <FactGrid
          className="grid-cols-2"
          items={[
            ['Runs', number(op.ready.partition_count)],
            ['Updates', number(op.ready.selected_assets.length)],
          ]}
        />
      ) : null}
      <ActionButton
        type="button"
        variant="outline"
        disabled={
          op.locked ||
          !op.inputValid ||
          !(op.target || op.noBranches) ||
          pending
        }
        onClick={() => void op.refreshEstimate()}
      >
        {pending ? 'Looking…' : 'See what will run'}
      </ActionButton>
      {op.estimate.kind === 'failed' && op.estimate.intent === op.intent ? (
        <Said tone="bad">{op.estimate.message}</Said>
      ) : null}
      {op.ready ? (
        <Said as="div" className="flex flex-col gap-1.5">
          <span>
            {words.on}{' '}
            <Mono>
              {op.ready.nessie_ref}
              {op.ready.ref_hash ? `@${op.ready.ref_hash.slice(0, 12)}` : null}
            </Mono>
          </span>
          <span>
            <HowItRuns
              job={
                op.ready.job_selection === 'automatic'
                  ? null
                  : op.ready.job_name
              }
              words={words}
            />
          </span>
          <span>Updates: {op.ready.selected_assets.join(', ')}</span>
          <span>
            {op.ready.partition_keys.length
              ? `For ${op.ready.partition_keys.join(', ')}`
              : 'All in one run.'}
          </span>
        </Said>
      ) : null}
      <p className="m-0 text-[12.5px] text-muted-foreground">
        This shows what will run before anything does. phlo can’t say yet how
        long it takes{words.orRows}.
      </p>
    </>
  )
}

function OperationResult({
  operation: op,
  words,
  env,
}: {
  operation: Materialization
  words: Words
  env: Env
}) {
  if (op.state.kind === 'failed')
    return (
      <Said tone="bad" as="div">
        {op.state.message} Trying again never runs it twice.{' '}
        <ActionButton
          type="button"
          variant="outline"
          onClick={() => op.reset(false)}
        >
          Change something
        </ActionButton>
      </Said>
    )
  if (op.state.kind !== 'incomplete') return null
  const result = op.state.response.result
  return (
    <Said tone="warn" as="div" className="flex flex-col gap-2">
      Not every run started. Look at the ones that did before you try again.
      {result.run_ids.map((run) => (
        <Link
          key={run}
          to="/runs/$runId"
          params={{ runId: run }}
          search={{ env }}
        >
          See the run {run.slice(0, 8)}
        </Link>
      ))}
      {result.runs
        .filter((run) => !run.accepted)
        .map((run, index) => (
          <Said tone="bad" key={index}>
            {run.message || 'This run did not start.'}
          </Said>
        ))}
      <ActionButton
        type="button"
        variant="outline"
        onClick={() => op.reset(true)}
      >
        {words.again}
      </ActionButton>
    </Said>
  )
}

function OperationFooter({
  operation: op,
  words,
  onClose,
}: {
  operation: Materialization
  words: Words
  onClose: () => void
}) {
  return (
    <DialogFooter className="flex-wrap">
      <span className="w-full text-[13px] text-muted-foreground @min-[40rem]/page:w-auto">
        Runs exactly what is listed above
      </span>
      <ActionButton
        type="button"
        variant="outline"
        disabled={op.state.kind === 'pending' || op.branchBusy}
        onClick={onClose}
        size="lg"
        className="ml-auto h-10 bg-card sm:h-9"
      >
        Close
      </ActionButton>
      <ActionButton
        type="submit"
        size="lg"
        className="h-10 sm:h-9"
        disabled={
          !op.canSubmit ||
          op.state.kind === 'pending' ||
          op.state.kind === 'incomplete'
        }
      >
        {op.state.kind === 'pending'
          ? 'Starting…'
          : op.state.kind === 'failed'
            ? 'Try again'
            : op.mode === 'latest'
              ? words.now
              : op.mode === 'full'
                ? 'Load everything again'
                : 'Load these days'}
      </ActionButton>
    </DialogFooter>
  )
}

export function MaterializeDialog(props: MaterializeDialogProps) {
  const { open, onClose, assetId, env, jobs, sendsTo, onExplicitPartitions } =
    props
  const words = wordsFor(sendsTo)
  const op = useMaterialization(props)
  const close = () => {
    if (op.state.kind === 'pending' || op.branchBusy) return
    // What has started is over with here: opening this again asks anew.
    if (op.state.kind === 'incomplete') op.reset(true)
    onClose()
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!value) close()
      }}
    >
      <DialogContent>
        <form
          onSubmit={(event) => void op.submit(event)}
          className="flex min-h-0 flex-col"
        >
          <DialogHeader>
            <DialogTitle>
              {props.initialMode === 'backfill' ? 'Load older days' : words.now}
            </DialogTitle>
            <DialogDescription>
              <Mono className="text-foreground">{assetId}</Mono> · via{' '}
              <Mono>
                <HowItRuns job={op.job} words={words} />
              </Mono>{' '}
              · {env}
            </DialogDescription>
          </DialogHeader>
          <DialogBody>
            <LoadingFields
              operation={op}
              jobs={jobs}
              modes={props.modes}
              words={words}
              onExplicitPartitions={onExplicitPartitions}
            />
            <WriteTargetField operation={op} file={sendsTo !== undefined} />
            {sendsTo ? null : (
              <CheckLine
                checked={op.rebuild}
                disabled={op.locked}
                onCheckedChange={op.setRebuild}
              >
                Also update what is built from it
              </CheckLine>
            )}
            <EstimatePanel operation={op} words={words} />
            {op.mode === 'full' ? (
              <Field>
                <FieldLabel htmlFor="mz-confirm">
                  Type {assetId} to load everything again
                </FieldLabel>
                <Input
                  id="mz-confirm"
                  disabled={op.locked}
                  value={op.destructive}
                  onChange={(event) => op.setDestructive(event.target.value)}
                />
                <FieldDescription>
                  This replaces every row. If your project asks for a second
                  sign-in step, do that first.
                </FieldDescription>
              </Field>
            ) : null}
            <CheckLine
              checked={op.confirmed}
              disabled={op.locked || !op.ready}
              onCheckedChange={op.setConfirmed}
            >
              {sendsTo
                ? sendsTo.length
                  ? `Yes, send it to ${listed(sendsTo)}.`
                  : 'Yes, write it.'
                : `Yes, change ${env} on ${
                    op.target ||
                    (op.noBranches ? 'the table everyone sees' : 'this branch')
                  }.`}
            </CheckLine>
            <OperationResult operation={op} words={words} env={env} />
          </DialogBody>
          <OperationFooter operation={op} words={words} onClose={close} />
        </form>
      </DialogContent>
      <NewBranchDialog
        key={`${env}:${op.branchOpen}`}
        open={op.branchOpen}
        env={env}
        refs={op.refs}
        busy={op.branchBusy}
        error={op.branchError}
        onClose={() => {
          if (!op.branchBusy) op.setBranchOpen(false)
        }}
        onCreate={(name, fromRef) => void op.addBranch(name, fromRef)}
      />
    </Dialog>
  )
}

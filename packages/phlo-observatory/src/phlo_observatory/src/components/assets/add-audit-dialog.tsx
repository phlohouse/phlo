/** Adds a check to a table: say what should be true, try it on some rows, then save it. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  createAuditProposal,
  publishAuditProposal,
  saveAuditProposal,
  testAuditProposal,
} from '@/lib/data/api/assets'
import { isBookkeeping, isNumber } from '@/lib/table-facts'
import { counted, errorWords } from '@/lib/words'
import { Mono } from '@/components/phlo/status'
import { ActionButton } from '@/components/phlo/action-button'
import { ChoiceItem, RadioGroup } from '@/components/ui/checkbox'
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
import { Notice, Said } from '@/components/ui/notice'
import { Fold } from '@/components/ui/fold'
import type {
  ApiAssetDetail,
  AuditProposal,
  AuditRule,
  AuditTestResult,
} from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

type Column = Pick<ApiAssetDetail['columns'][number], 'name' | 'type'>
type Kind = AuditRule['kind']

const kinds = {
  not_null: 'It is never empty',
  unique: 'No two rows have the same',
  range: 'It is between two numbers',
} satisfies Record<Kind, string>
const isKind = (value: unknown): value is Kind =>
  typeof value === 'string' && value in kinds

type Tried = {
  proposal: AuditProposal
  result: AuditTestResult | null
  /** Why it could not be tried. It can still be saved. */
  why: string | null
}
type State =
  | { kind: 'asking'; problem?: string }
  | { kind: 'trying' }
  | {
      kind: 'tried'
      tried: Tried
      busy?: 'save' | 'publish'
      problem?: string
    }
  | { kind: 'saved'; path: string }
  | { kind: 'published'; url: string }

/** What is wrong with the two numbers, in words. */
export function boundsProblem(minimum: string, maximum: string) {
  const [low, high] = [minimum, maximum].map((text) =>
    text.trim() === '' ? NaN : Number(text),
  )
  if (!Number.isFinite(low) || !Number.isFinite(high))
    return 'Fill in the lowest and the highest number.'
  return low > high ? 'The lowest number is above the highest.' : null
}

const fittingName = (kind: Kind, column: string) =>
  `${kind}_${column}`.replace(/[^A-Za-z0-9_]/g, '_').slice(0, 64)

/** What has been filled in, and the rule that it makes. */
function useCheckForm(columns: Array<Column>) {
  const own = columns.filter((item) => !isBookkeeping(item))
  const numbers = own.filter((item) => isNumber(item.type))
  const [kind, setKind] = React.useState<Kind>('not_null')
  const [picked, setColumn] = React.useState('')
  const [named, setNamed] = React.useState<string | null>(null)
  const [minimum, setMinimum] = React.useState('')
  const [maximum, setMaximum] = React.useState('')
  const [policy, setPolicy] = React.useState<'block' | 'warn'>('block')
  const offered = kind === 'range' ? numbers : own
  const column = offered.some((item) => item.name === picked)
    ? picked
    : (offered.at(0)?.name ?? '')
  const name = named ?? fittingName(kind, column)
  const bounds = kind === 'range' ? boundsProblem(minimum, maximum) : null
  const rule: AuditRule =
    kind === 'range'
      ? { kind, column, minimum: Number(minimum), maximum: Number(maximum) }
      : { kind, column }
  return {
    hasNumbers: numbers.length > 0,
    offered,
    kind,
    setKind,
    column,
    setColumn,
    name,
    setNamed,
    minimum,
    setMinimum,
    maximum,
    setMaximum,
    policy,
    setPolicy,
    bounds,
    rule,
    complete: Boolean(name) && Boolean(column) && bounds === null,
  }
}
type CheckForm = ReturnType<typeof useCheckForm>

export function AddAuditDialog({
  open,
  onClose,
  assetId,
  env,
  columns,
}: {
  open: boolean
  onClose: () => void
  assetId: string
  env: Env
  columns: Array<Column>
}) {
  const router = useRouter()
  const form = useCheckForm(columns)
  const [state, setState] = React.useState<State>({ kind: 'asking' })
  const busy =
    state.kind === 'trying' ||
    (state.kind === 'tried' && state.busy !== undefined)

  async function look(event: React.FormEvent) {
    event.preventDefault()
    if (busy || !form.complete) return
    setState({ kind: 'trying' })
    try {
      const proposal = await createAuditProposal({
        data: {
          env,
          id: assetId,
          check_name: form.name,
          rules: [form.rule],
          failure_policy: form.policy,
          idempotency_key: crypto.randomUUID(),
          confirmed: true,
        },
      })
      const data = { env, id: assetId, proposal_id: proposal.proposal_id }
      const tried = await testAuditProposal({ data }).then(
        (result) => ({ result, why: null }),
        (reason: unknown) => ({ result: null, why: errorWords(reason) }),
      )
      setState({ kind: 'tried', tried: { proposal, ...tried } })
    } catch (reason) {
      setState({ kind: 'asking', problem: errorWords(reason) })
    }
  }

  async function finish(way: 'save' | 'publish') {
    if (state.kind !== 'tried' || state.busy) return
    const { tried } = state
    const { proposal } = tried
    const data = { env, id: assetId, proposal_id: proposal.proposal_id }
    setState({ kind: 'tried', tried, busy: way })
    try {
      if (way === 'save') {
        const { file_path: path } = await saveAuditProposal({ data })
        setState({ kind: 'saved', path })
        void router.invalidate()
        return
      }
      // The same key when it is asked again: never two pull requests.
      const storageKey = `phlo:audit-publish:${env}:${assetId}:${proposal.proposal_id}`
      const key = sessionStorage.getItem(storageKey) ?? crypto.randomUUID()
      sessionStorage.setItem(storageKey, key)
      const { pull_request_url: url } = await publishAuditProposal({
        data: {
          ...data,
          expected_source_digest: proposal.source_digest,
          idempotency_key: key,
          confirmed: true,
        },
      })
      setState({ kind: 'published', url })
    } catch (reason) {
      setState({ kind: 'tried', tried, problem: errorWords(reason) })
    }
  }

  const done = state.kind === 'saved' || state.kind === 'published'
  function close() {
    if (busy) return
    // The next time asks for another check.
    if (done) {
      setState({ kind: 'asking' })
      form.setNamed(null)
    }
    onClose()
  }
  const tried = state.kind === 'tried' ? state.tried : null

  return (
    <Dialog open={open} onOpenChange={(value) => (value ? null : close())}>
      <DialogContent>
        <form
          onSubmit={(event) => void look(event)}
          className="flex min-h-0 flex-col"
        >
          <DialogHeader>
            <DialogTitle>Add a check</DialogTitle>
            <DialogDescription>
              <Mono>{assetId}</Mono> · {env}
            </DialogDescription>
          </DialogHeader>
          <DialogBody>
            {state.kind === 'asking' || state.kind === 'trying' ? (
              <CheckFields
                form={form}
                busy={busy}
                problem={state.kind === 'asking' ? state.problem : undefined}
              />
            ) : (
              <Outcome state={state} />
            )}
          </DialogBody>
          <DialogFooter className="flex-wrap">
            {tried ? (
              <ActionButton
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setState({ kind: 'asking' })}
                size="lg"
                className="h-10 bg-card sm:h-9"
              >
                Change it
              </ActionButton>
            ) : null}
            <ActionButton
              type="button"
              variant="outline"
              disabled={busy}
              onClick={close}
              size="lg"
              className="ml-auto h-10 bg-card sm:h-9"
            >
              Close
            </ActionButton>
            {tried ? (
              <Ways
                proposal={tried.proposal}
                busy={state.kind === 'tried' ? state.busy : undefined}
                onFinish={(way) => void finish(way)}
              />
            ) : done ? null : (
              <ActionButton
                type="submit"
                size="lg"
                className="h-10 sm:h-9"
                disabled={busy || !form.complete}
              >
                {state.kind === 'trying' ? 'Trying it…' : 'Try it'}
              </ActionButton>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function CheckFields({
  form,
  busy,
  problem,
}: {
  form: CheckForm
  busy: boolean
  problem?: string
}) {
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <span id="aa-kind" className="text-[13.5px] font-medium">
          What should always be true
        </span>
        <RadioGroup
          aria-labelledby="aa-kind"
          value={form.kind}
          disabled={busy}
          onValueChange={(value) => {
            if (isKind(value)) form.setKind(value)
          }}
          className="flex-col flex-nowrap"
        >
          {Object.entries(kinds)
            .filter(([value]) => value !== 'range' || form.hasNumbers)
            .map(([value, words]) => (
              <ChoiceItem key={value} value={value}>
                {words}
              </ChoiceItem>
            ))}
        </RadioGroup>
      </div>
      <Field>
        <FieldLabel htmlFor="aa-column">Column</FieldLabel>
        <Select
          id="aa-column"
          value={form.column}
          disabled={busy}
          onValueChange={form.setColumn}
          options={form.offered.map((item) => ({
            value: item.name,
            label: <Mono className="text-[13px]">{item.name}</Mono>,
          }))}
        />
      </Field>
      {form.kind === 'range' ? (
        <div className="flex flex-col gap-1.5">
          <div className="grid grid-cols-2 gap-3">
            <Field>
              <FieldLabel htmlFor="aa-min">Lowest</FieldLabel>
              <Input
                id="aa-min"
                type="number"
                step="any"
                value={form.minimum}
                disabled={busy}
                onChange={(event) => form.setMinimum(event.target.value)}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="aa-max">Highest</FieldLabel>
              <Input
                id="aa-max"
                type="number"
                step="any"
                value={form.maximum}
                disabled={busy}
                onChange={(event) => form.setMaximum(event.target.value)}
              />
            </Field>
          </div>
          {form.bounds ? <Said>{form.bounds}</Said> : null}
        </div>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <span id="aa-fail" className="text-[13.5px] font-medium">
          When a row breaks it
        </span>
        <RadioGroup
          aria-labelledby="aa-fail"
          disabled={busy}
          value={form.policy}
          onValueChange={(value) => {
            if (value === 'block' || value === 'warn') form.setPolicy(value)
          }}
          className="flex-col flex-nowrap"
        >
          <ChoiceItem value="block">
            Stop, so that nothing is built from it
          </ChoiceItem>
          <ChoiceItem value="warn">Only warn</ChoiceItem>
        </RadioGroup>
      </div>
      <Field>
        <FieldLabel htmlFor="aa-name">Name</FieldLabel>
        <Input
          id="aa-name"
          required
          pattern="[A-Za-z][A-Za-z0-9_]*"
          maxLength={64}
          value={form.name}
          disabled={busy}
          onChange={(event) => form.setNamed(event.target.value)}
          className="font-mono text-[13px]"
        />
        <FieldDescription>Letters, numbers and underscores.</FieldDescription>
      </Field>
      {problem ? <Notice tone="bad">{problem}</Notice> : null}
    </>
  )
}

/** Save it here, or ask for a pull request: whichever this project has. */
function Ways({
  proposal,
  busy,
  onFinish,
}: {
  proposal: AuditProposal
  busy: 'save' | 'publish' | undefined
  onFinish: (way: 'save' | 'publish') => void
}) {
  return (
    <>
      {proposal.can_open_pull_request ? (
        <ActionButton
          type="button"
          variant={proposal.can_save ? 'outline' : 'default'}
          size="lg"
          className="h-10 sm:h-9"
          disabled={busy !== undefined}
          onClick={() => onFinish('publish')}
        >
          {busy === 'publish' ? 'Asking…' : 'Open a pull request'}
        </ActionButton>
      ) : null}
      {proposal.can_save ? (
        <ActionButton
          type="button"
          size="lg"
          className="h-10 sm:h-9"
          disabled={busy !== undefined}
          onClick={() => onFinish('save')}
        >
          {busy === 'save' ? 'Saving…' : 'Save the check'}
        </ActionButton>
      ) : null}
    </>
  )
}

function Outcome({
  state,
}: {
  state: Extract<State, { kind: 'tried' | 'saved' | 'published' }>
}) {
  if (state.kind === 'saved')
    return (
      <Notice tone="ok">
        Saved. It runs with the table’s next load, and then shows under Checks.
        It is in <Mono className="break-all">{state.path}</Mono>.
      </Notice>
    )
  if (state.kind === 'published')
    return (
      <Notice tone="ok">
        The check goes in once someone merges it.{' '}
        <a href={state.url} target="_blank" rel="noreferrer">
          Open the pull request
        </a>
      </Notice>
    )
  return <TriedCheck tried={state.tried} problem={state.problem} />
}

function TriedCheck({
  tried: { proposal, result, why },
  problem,
}: {
  tried: Tried
  problem?: string
}) {
  const wrong = result?.results.reduce(
    (sum, rule) => sum + rule.failure_count,
    0,
  )
  return (
    <>
      {result ? (
        <Notice tone={result.passed ? 'ok' : 'warn'}>
          {result.rows_checked === 0
            ? 'The table has no rows yet, so there was nothing to try it on.'
            : `${
                result.passed
                  ? 'Every row passes'
                  : wrong
                    ? `${counted(wrong, 'row')} would not pass`
                    : 'It would not pass'
              }, of the ${result.sampled ? 'first ' : ''}${counted(result.rows_checked, 'row')}${
                result.sampled ? '. The rest is not looked at yet' : ''
              }.`}
        </Notice>
      ) : (
        <Notice tone="warn">It could not be tried. {why}</Notice>
      )}
      {!proposal.can_save && !proposal.can_open_pull_request ? (
        <Said>
          This project has its changes reviewed, and has nowhere to send them.
          Put the file below in the project yourself.
        </Said>
      ) : null}
      <Fold title="The file it makes">
        <Mono className="break-all">{proposal.file_path}</Mono>
        <pre className="overflow-auto rounded-lg bg-sunken p-3 text-xs">
          {proposal.source}
        </pre>
      </Fold>
      {problem ? <Notice tone="bad">{problem}</Notice> : null}
    </>
  )
}

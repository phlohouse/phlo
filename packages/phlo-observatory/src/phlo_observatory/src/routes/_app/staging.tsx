/** What differs between staging and the live environment, its checks, and the way to bring it live. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { RefreshCwIcon } from 'lucide-react'
import {
  getStagingOverview,
  promoteStaging,
  resyncStaging,
  runStagingChecks,
  stagingChecksPassed,
} from '@/lib/data/api/staging'
import { requirePage, useCan } from '@/lib/capability-pages'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { number } from '@/lib/words'
import { checkNames } from '@/components/branches/check-names'
import { ActionButton } from '@/components/phlo/action-button'
import { PageHeader } from '@/components/phlo/page'
import { SigningNote, useSigning } from '@/components/phlo/signing'
import { EmptyState } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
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
import { FactStrip, Facts } from '@/components/ui/facts'
import { Field, FieldLabel } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Block, BlockPair, Line, Lines, Pane } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { MarkTone } from '@/components/ui/marks'
import type { StagingCandidate, StagingChecks } from '@/lib/data/api/staging'

export const Route = createFileRoute('/_app/staging')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps, context }) => {
    requirePage('staging', context)
    return getStagingOverview({ data: { env: deps.env } })
  },
  head: () => ({ meta: [{ title: 'Staging · phlo' }] }),
  component: StagingPage,
})

function operationKey(action: string, intent: string) {
  const storageKey = `phlo:staging:${action}:${intent}`
  const existing = sessionStorage.getItem(storageKey)
  if (existing) return existing
  const value = crypto.randomUUID()
  sessionStorage.setItem(storageKey, value)
  return value
}

function StagingPage() {
  const data = Route.useLoaderData()
  if (data.kind === 'not_source')
    return (
      <>
        <PageHeader title="Staging" />
        <EmptyState
          title="Nothing goes live from here"
          className="m-3"
          action={
            data.source ? (
              <Link
                to="/staging"
                search={{ env: data.source }}
                className={buttonVariants()}
              >
                Go to {data.source}
              </Link>
            ) : undefined
          }
        >
          This page brings changes from one environment to another. The
          project’s settings say which two.
        </EmptyState>
      </>
    )
  return (
    <StagingOverview candidate={data.candidate} history={data.history.items} />
  )
}

type History = Array<{
  timestamp: string
  operation: string
  target: string
  subject: string
  result: { resulting_code_version?: string }
}>

const passedOf = (candidate: StagingCandidate, checks?: StagingChecks) => {
  const passed = checks
    ? checks.items.filter((item) => item.status === 'passed')
    : candidate.check_readiness.filter((item) => item.status === 'ready')
  return `${passed.length} of ${candidate.check_readiness.length} passed`
}

function StagingOverview({
  candidate,
  history,
}: {
  candidate: StagingCandidate
  history: History
}) {
  const router = useRouter()
  const canCopy = useCan('staging')('move')
  const zone = useTimeZone()
  const [checks, setChecks] = React.useState<StagingChecks>()
  const [busy, setBusy] = React.useState<'checks' | 'promote' | 'resync'>()
  const [error, setError] = React.useState<string>()
  const [dialog, setDialog] = React.useState<'promote' | 'resync'>()
  const candidateId = candidate.candidate_id
  React.useEffect(() => {
    setChecks(undefined)
    setError(undefined)
    setDialog(undefined)
  }, [candidateId])

  const run = async (
    kind: NonNullable<typeof busy>,
    work: () => Promise<unknown>,
  ) => {
    if (busy) return
    setBusy(kind)
    setError(undefined)
    try {
      await work()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'That did not work.')
    } finally {
      setBusy(undefined)
    }
  }
  const refresh = async () => {
    setChecks(undefined)
    setDialog(undefined)
    await router.invalidate()
  }
  const checkCandidate = async () => {
    setChecks(undefined)
    const result = await runStagingChecks({
      data: {
        env: candidate.env,
        candidateId,
        idempotencyKey: operationKey('checks', candidateId),
      },
    })
    sessionStorage.removeItem(`phlo:staging:checks:${candidateId}`)
    setChecks(result)
  }
  const checksPassed = stagingChecksPassed(
    candidate.candidate_id,
    candidate.check_readiness,
    checks,
  )

  return (
    <>
      <PageHeader
        title="Staging"
        actions={
          <>
            <Button
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() => void refresh()}
            >
              <RefreshCwIcon /> Look again
            </Button>
            {canCopy ? (
              <ActionButton
                operation="v1_staging_resync"
                variant="outline"
                disabled={Boolean(busy)}
                onClick={() => setDialog('resync')}
              >
                Copy the live data again…
              </ActionButton>
            ) : null}
            <ActionButton
              operation="v1_staging_promote"
              variant={checksPassed ? 'default' : 'outline'}
              disabled={
                Boolean(busy) || !checksPassed || !candidate.code_paths.length
              }
              onClick={() => setDialog('promote')}
            >
              Put it live…
            </ActionButton>
          </>
        }
      />
      <Pane>
        {error && !dialog ? (
          <Said tone="bad" className="border-b border-line px-3 py-1.5">
            {error}
          </Said>
        ) : null}
        <FactStrip
          items={[
            [
              'Files that differ',
              candidate.code_changes.length
                ? number(candidate.code_changes.length)
                : 'None',
            ],
            ...(candidate.code_paths.length
              ? [['Checks', passedOf(candidate, checks)] as const]
              : []),
            [
              'From and to',
              `${candidate.staging_ref} to ${candidate.prod_ref}`,
            ],
            ['Seen', dayAndClock(candidate.observed_at, zone)],
          ]}
        />
        <BlockPair>
          <Differences candidate={candidate} />
          {candidate.code_paths.length ? (
            <Checks
              candidate={candidate}
              checks={checks}
              busy={busy}
              onRun={() => void run('checks', checkCandidate)}
            />
          ) : (
            <Block title="Checks">
              <Said>They run once a file differs.</Said>
            </Block>
          )}
        </BlockPair>
        <BlockPair>
          <WhereEachIs candidate={candidate} />
          <OnlyInOne candidate={candidate} />
        </BlockPair>
        <Before history={history} zone={zone} />
      </Pane>
      <ConfirmDialog
        kind="resync"
        open={dialog === 'resync'}
        busy={busy === 'resync'}
        error={error}
        candidate={candidate}
        onClose={() => !busy && setDialog(undefined)}
        onSubmit={() =>
          run('resync', async () => {
            await resyncStaging({
              data: {
                env: candidate.env,
                expectedProdHash: candidate.prod_hash,
                expectedStagingHash: candidate.staging_hash,
                confirm: true,
                idempotencyKey: operationKey(
                  'resync',
                  `${candidate.prod_hash}<-${candidate.staging_hash}`,
                ),
              },
            })
            await refresh()
          })
        }
      />
      <ConfirmDialog
        kind="promote"
        open={dialog === 'promote'}
        busy={busy === 'promote'}
        error={error}
        candidate={candidate}
        onClose={() => !busy && setDialog(undefined)}
        onSubmit={(justification) =>
          run('promote', async () => {
            await promoteStaging({
              data: {
                env: candidate.env,
                candidateId,
                prodRef: candidate.prod_ref,
                stagingRef: candidate.staging_ref,
                justification,
                confirm: true,
                signatureKey: operationKey(
                  'signature',
                  `${candidateId}:${justification}`,
                ),
                idempotencyKey: operationKey(
                  'promote',
                  `${candidateId}:${justification}`,
                ),
              },
            })
            await refresh()
          })
        }
      />
    </>
  )
}

function ConfirmDialog({
  kind,
  open,
  busy,
  error,
  candidate,
  onClose,
  onSubmit,
}: {
  kind: 'promote' | 'resync'
  open: boolean
  busy: boolean
  error?: string
  candidate: StagingCandidate
  onClose: () => void
  onSubmit: (justification: string) => void
}) {
  const [confirmed, setConfirmed] = React.useState(false),
    [justification, setJustification] = React.useState('')
  const promote = kind === 'promote'
  const signing = useSigning()
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!value && !busy) onClose()
      }}
    >
      <DialogContent>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            if (!busy && confirmed && (!promote || justification.trim()))
              onSubmit(justification.trim())
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {promote ? 'Put these files live?' : 'Copy the live data again?'}
            </DialogTitle>
            <DialogDescription className="break-all">
              {promote
                ? `${candidate.prod_ref} gets the files of ${candidate.staging_ref}, and its jobs start to use them. Its tables stay as they are.`
                : `${candidate.staging_ref} gets the tables of ${candidate.prod_ref} as they are now. Data that is only in ${candidate.staging_ref} is lost.`}
            </DialogDescription>
          </DialogHeader>
          <DialogBody>
            {promote ? (
              <Field>
                <FieldLabel>Why?</FieldLabel>
                <Textarea
                  required
                  maxLength={1000}
                  rows={3}
                  value={justification}
                  onChange={(event) => setJustification(event.target.value)}
                />
              </Field>
            ) : null}
            <CheckLine
              checked={confirmed}
              onCheckedChange={(value) => setConfirmed(value === true)}
            >
              {promote
                ? 'I sign this with my name.'
                : 'I know that this data is lost.'}
            </CheckLine>
            {promote ? <SigningNote /> : null}
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={onClose}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant={promote ? 'default' : 'destructive'}
              disabled={
                busy ||
                !confirmed ||
                (promote && (!signing.allowed || !justification.trim()))
              }
            >
              {busy
                ? 'Working…'
                : promote
                  ? 'Sign and put live'
                  : 'Copy it again'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

const statuses: Record<string, string> = {
  A: 'New',
  M: 'Changed',
  D: 'Gone',
  R: 'Renamed',
}

function Differences({ candidate }: { candidate: StagingCandidate }) {
  const changes = candidate.code_changes.map((entry, index) => {
    const at = entry.indexOf('\t')
    return at < 0
      ? { status: '', path: candidate.code_paths[index] ?? entry }
      : { status: entry.slice(0, at), path: entry.slice(at + 1) }
  })
  return (
    <Block title="Files that differ">
      {changes.length ? (
        <div className="max-h-64 overflow-y-auto">
          <Lines label="Files that differ">
            {changes.map(({ status, path }) => (
              <Line key={path} aside={statuses[status.charAt(0)]}>
                <span className="font-mono text-[12.5px]" title={path}>
                  {path}
                </span>
              </Line>
            ))}
          </Lines>
        </div>
      ) : (
        <Said>
          Nothing differs, so there is nothing to put live. Tables are not part
          of this: only the project’s files are.
        </Said>
      )}
    </Block>
  )
}

const readiness: Record<
  StagingCandidate['check_readiness'][number]['status'],
  { says: string; tone: MarkTone }
> = {
  // The API calls a check ready once its run for these files has worked.
  ready: { says: 'Passed', tone: 'ok' },
  unconfigured: { says: 'Not set up', tone: 'warn' },
  missing_job: { says: 'Its job is gone', tone: 'warn' },
  missing_evidence: { says: 'Not run yet', tone: 'none' },
  stale_evidence: { says: 'Ran on older files', tone: 'warn' },
  failed: { says: 'Failed', tone: 'bad' },
  running: { says: 'Running', tone: 'now' },
  unavailable: { says: 'Not known', tone: 'warn' },
}
const results: Record<
  StagingChecks['items'][number]['status'],
  { says: string; tone: MarkTone }
> = {
  passed: { says: 'Passed', tone: 'ok' },
  failed: { says: 'Failed', tone: 'bad' },
  unavailable: { says: 'Could not run', tone: 'warn' },
}

/** Where the words of the API add to the one word in the row. */
const explains = new Set<string>(['missing_job', 'failed', 'unavailable'])

function Checks({
  candidate,
  checks,
  busy,
  onRun,
}: {
  candidate: StagingCandidate
  checks?: StagingChecks
  busy?: string
  onRun: () => void
}) {
  const rows = checks
    ? checks.items.map((item) => ({ ...item, ...results[item.status] }))
    : candidate.check_readiness.map((item) => ({
        ...item,
        ...readiness[item.status],
      }))
  return (
    <Block
      title="Checks"
      aside={
        <ActionButton
          operation="v1_staging_checks"
          variant="link"
          disabled={Boolean(busy) || !candidate.check_configuration_ready}
          onClick={onRun}
        >
          {busy === 'checks' ? 'Running…' : 'Run checks'}
        </ActionButton>
      }
    >
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {rows.map(({ name, status, says, tone, message, run_id: runId }) => (
          <li key={name}>
            <span className="flex items-center gap-2">
              <StateMark tone={tone} />
              <span className="min-w-0 flex-1">{checkNames[name]}</span>
              {runId ? (
                <Link
                  to="/runs/$runId"
                  params={{ runId }}
                  search={{ env: candidate.env }}
                >
                  Open the run
                </Link>
              ) : null}
              <span className="text-text-3">{says}</span>
            </span>
            {message && explains.has(status) ? (
              <Said className="ml-4 text-[12.5px]">{message}</Said>
            ) : null}
          </li>
        ))}
      </ul>
      {candidate.check_configuration_ready ? null : (
        <Said className="mt-1.5">
          To set them up, name one job for each in{' '}
          <span className="font-mono text-[12px]">
            PHLO_PROMOTION_DAGSTER_CHECK_JOBS
          </span>
          , in the order tests, contracts, audits.
        </Said>
      )}
    </Block>
  )
}

function WhereEachIs({ candidate }: { candidate: StagingCandidate }) {
  const commit = (value: string) => (
    <span className="font-mono text-[12.5px]" title={value}>
      {value.slice(0, 12)}
    </span>
  )
  return (
    <Block title="Where each of them is">
      <Facts
        keyWidth={110}
        items={[
          ['Files here', commit(candidate.staging_git_revision)],
          ['Files live', commit(candidate.prod_git_revision)],
          ['Tables here', commit(candidate.staging_hash)],
          ['Tables live', commit(candidate.prod_hash)],
          ['Runs here in', candidate.staging_location],
          ['Runs live in', candidate.dagster_location],
        ]}
      />
    </Block>
  )
}

/** The jobs and tables that one of the two has and the other does not. */
function OnlyInOne({ candidate }: { candidate: StagingCandidate }) {
  const parts = [
    ['Jobs', candidate.jobs],
    ['Tables', candidate.copy_inventory],
  ] as const
  return (
    <Block title="Jobs and tables">
      <div className="flex max-h-64 flex-col gap-2 overflow-y-auto">
        {parts.map(([name, { prod, staging }]) => {
          const live = new Set(prod)
          const here = new Set(staging)
          const only = [
            ...staging
              .filter((item) => !live.has(item))
              .map((item) => ({ item, where: 'Only here' })),
            ...prod
              .filter((item) => !here.has(item))
              .map((item) => ({ item, where: 'Only live' })),
          ]
          return (
            <div key={name}>
              <Said>
                {name}: {number(here.size)} here, {number(live.size)} live
                {only.length ? '.' : ', with the same names.'}
              </Said>
              {only.length ? (
                <Lines label={`${name} that only one has`}>
                  {only.map(({ item, where }) => (
                    <Line key={`${where}:${item}`} aside={where}>
                      <span className="font-mono text-[12.5px]" title={item}>
                        {item}
                      </span>
                    </Line>
                  ))}
                </Lines>
              ) : null}
            </div>
          )
        })}
      </div>
    </Block>
  )
}

function Before({ history, zone }: { history: History; zone: string }) {
  return (
    <Block title="What was brought live before" flush={history.length > 0}>
      {history.length ? (
        <DataTable
          label="What was brought live before"
          frameless
          stacks
          rows={history.toReversed()}
          columns={[
            { key: 'who', head: 'Who', cell: (item) => item.subject },
            {
              key: 'files',
              head: 'Files',
              kind: 'code',
              width: '130px',
              title: (item) => item.result.resulting_code_version,
              cell: (item) =>
                item.result.resulting_code_version?.slice(0, 12) ?? '',
            },
            {
              key: 'when',
              head: 'When',
              width: '120px',
              cell: (item) => dayAndClock(item.timestamp, zone),
            },
          ]}
        />
      ) : (
        <Said>Nothing was brought live from here yet.</Said>
      )}
    </Block>
  )
}

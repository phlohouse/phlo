/** Environment-scoped Write-Audit-Publish observations and approval before publish. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { RefreshCwIcon, ShieldCheckIcon } from 'lucide-react'
import type { Env } from '@/lib/data/types'
import { decideWapApproval, getWapRuns } from '@/lib/data/api/branches'
import { Button } from '@/components/ui/button'
import { ActionButton } from '@/components/phlo/action-button'
import { ActionGroup } from '@/components/ui/action-group'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { Mono } from '@/components/phlo/status'

type WapPage = Awaited<ReturnType<typeof getWapRuns>>
type WapRun = WapPage['items'][number]
type Approval = NonNullable<WapRun['approval']>
type LoadState =
  | { status: 'loading' }
  | { status: 'ready'; data: WapPage }
  | { status: 'error'; message: string }

const timestamps = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  timeZone: 'UTC',
})
const branchLabels = {
  present: 'Present in Nessie',
  absent: 'Not present in Nessie',
  unknown: 'Branch state not observed',
  not_applicable: 'Candidate namespace · no Nessie branch',
}

function requirement(item: string) {
  if (item === 'wap.require_approval') return 'project policy'
  if (item === 'approval_policy_unavailable') return 'asset policy unreadable'
  return item.replace(/^asset:/, '')
}

function ApprovalSummary({
  approval,
  onReview,
}: {
  approval: Approval
  onReview?: () => void
}) {
  if (approval.state === 'awaiting')
    return (
      <div className="mt-2 flex flex-col items-start gap-1.5">
        <Badge variant="warn">
          {approval.stale
            ? 'Changed since approval · waiting again'
            : 'Waiting for approval'}
        </Badge>
        <span className="text-xs text-muted-foreground">
          Required by {approval.required_by.map(requirement).join(', ')}
        </span>
        {onReview ? (
          <ActionButton
            operation="v1_wap_approval"
            size="sm"
            variant="outline"
            onClick={onReview}
          >
            <ShieldCheckIcon /> Review
          </ActionButton>
        ) : null}
      </div>
    )
  return (
    <div className="mt-2 flex flex-col items-start gap-1">
      <Badge variant={approval.state === 'approved' ? 'ok' : 'bad'}>
        {approval.state === 'approved' ? 'Approved' : 'Rejected'}
      </Badge>
      <span className="text-xs text-muted-foreground">
        by {approval.decided_by}
        {approval.decided_at
          ? ` · ${timestamps.format(new Date(approval.decided_at))} UTC`
          : ''}
      </span>
      {approval.reason ? (
        <span className="text-xs text-muted-foreground">
          “{approval.reason}”
        </span>
      ) : null}
    </div>
  )
}

function decisionKey(env: string, run: WapRun, decision: string) {
  const storageKey = `phlo:wap:${env}:${run.logical_run_id}:${run.approval?.candidate}:${decision}`
  const existing = sessionStorage.getItem(storageKey)
  if (existing) return existing
  const key = crypto.randomUUID()
  sessionStorage.setItem(storageKey, key)
  return key
}

export function ApprovalDialog({
  env,
  run,
  onClose,
  onDecided,
}: {
  env: Env
  run: WapRun
  onClose: () => void
  onDecided: () => void
}) {
  const [reason, setReason] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const approval = run.approval
  const candidate = approval?.candidate
  if (!approval || !candidate) return null
  const decide = (decision: 'approved' | 'rejected') => {
    setBusy(true)
    setError(undefined)
    decideWapApproval({
      data: {
        env,
        logicalRunId: run.logical_run_id,
        decision,
        candidate,
        reason: reason.trim() || undefined,
        confirmed: true,
        idempotencyKey: decisionKey(env, run, decision),
      },
    })
      .then(() => {
        onDecided()
        onClose()
      })
      .catch((caught: unknown) =>
        setError(
          caught instanceof Error ? caught.message : 'The decision failed.',
        ),
      )
      .finally(() => setBusy(false))
  }
  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-[600px]">
        <DialogHeader>
          <DialogTitle>
            <ShieldCheckIcon className="mr-2 inline size-4" />
            Approve publication of <Mono>{run.logical_run_id}</Mono>
          </DialogTitle>
        </DialogHeader>
        <DialogBody>
          <p className="m-0 text-sm text-muted-foreground">
            Checks passed on <Mono>{run.staging_ref}</Mono>. Publishing is held
            until someone approves this exact candidate. If it changes, it is
            held again.
          </p>
          <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-sm">
            <dt className="text-muted-foreground">Candidate</dt>
            <dd className="m-0 min-w-0 break-all">
              <Mono>{candidate}</Mono>
            </dd>
            <dt className="text-muted-foreground">Required by</dt>
            <dd className="m-0">
              {approval.required_by.map(requirement).join(', ')}
            </dd>
            <dt className="text-muted-foreground">Job</dt>
            <dd className="m-0">{run.job_id}</dd>
          </dl>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="wap-approval-reason">
              Reason (required to reject)
            </Label>
            <Textarea
              id="wap-approval-reason"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={2000}
              rows={3}
            />
          </div>
          <p className="m-0 text-xs text-muted-foreground">
            Your name, the time and this reason are kept with the run's
            evidence.
          </p>
          {error ? (
            <p className="m-0 text-sm text-bad-text" role="alert">
              {error}
            </p>
          ) : null}
        </DialogBody>
        <DialogFooter className="flex-wrap">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <ActionGroup>
            <ActionButton
              operation="v1_wap_approval"
              variant="destructive"
              disabled={busy || !reason.trim()}
              onClick={() => decide('rejected')}
            >
              Reject
            </ActionButton>
            <ActionButton
              operation="v1_wap_approval"
              disabled={busy}
              onClick={() => decide('approved')}
            >
              Approve and publish
            </ActionButton>
          </ActionGroup>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function WapObservations({
  data,
  onReview,
}: {
  data: WapPage
  onReview?: (run: WapRun) => void
}) {
  return (
    <>
      <p className="mt-0 mb-5 max-w-3xl text-sm text-muted-foreground">
        Temporary staging references for {data.env} runs. Branch-based WAP uses
        a Nessie branch; snapshot-based WAP uses a candidate namespace. Run
        success does not establish that data was published.
      </p>
      {!data.catalog_available ? (
        <p role="status" className="mb-4 text-sm text-warn-ink">
          The complete Nessie reference list is unavailable. Missing branches
          cannot be confirmed. Run observations remain visible.
        </p>
      ) : null}
      {data.scan_limited ? (
        <p role="status" className="mb-4 text-sm text-warn-ink">
          Showing matches within the {data.scan_limit} most recent orchestrator
          runs. Older WAP runs and uncorrelated branches may not appear.
        </p>
      ) : null}
      {data.items.length === 0 ? (
        <div className="border-y border-line py-8">
          <h3 className="mt-0 mb-2 text-base font-medium">
            No WAP runs observed
          </h3>
          <p className="m-0 max-w-2xl text-sm text-muted-foreground">
            No matching launches were found in {data.scanned_runs} available
            orchestrator runs. References without verified environment identity
            are not included. This does not prove that no temporary branches
            exist.
          </p>
        </div>
      ) : (
        <div role="table" aria-label={`${data.env} WAP observations`}>
          <div
            role="row"
            className="hidden grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1.3fr)_minmax(0,1.5fr)] gap-4 border-b border-line py-2 text-xs text-muted-foreground md:grid"
          >
            {[
              'Staging reference',
              'Run status',
              'Reported lifecycle',
              'Job / run',
            ].map((label) => (
              <div role="columnheader" key={label}>
                {label}
              </div>
            ))}
          </div>
          {data.items.map((run) => (
            <div
              role="row"
              key={run.run_id}
              className="grid gap-3 border-b border-line py-4 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1.3fr)_minmax(0,1.5fr)] md:gap-4"
            >
              <div role="cell" className="min-w-0">
                <Mono className="block break-all text-sm">
                  {run.staging_ref}
                </Mono>
                <div className="mt-1 text-xs text-muted-foreground">
                  {run.strategy === 'unknown'
                    ? 'Strategy not observed'
                    : `${run.strategy} WAP`}
                  {run.catalog_system ? ` · ${run.catalog_system}` : ''}
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {branchLabels[run.branch_state]}
                </div>
                {run.branch_hash ? (
                  <Mono
                    className="mt-1 block text-xs text-muted-foreground"
                    title={run.branch_hash}
                  >
                    {run.branch_hash.slice(0, 12)}
                  </Mono>
                ) : null}
              </div>
              <div role="cell">
                <span className="mr-2 text-xs text-muted-foreground md:hidden">
                  Run
                </span>
                <Badge variant={run.status === 'FAILURE' ? 'bad' : 'outline'}>
                  {run.status.toLowerCase().replaceAll('_', ' ')}
                </Badge>
                <time
                  className="mt-1 block text-xs text-muted-foreground"
                  dateTime={run.created_at}
                  title={run.created_at}
                >
                  {timestamps.format(new Date(run.created_at))} UTC
                </time>
              </div>
              <div role="cell" className="text-sm">
                <span className="mr-2 text-xs text-muted-foreground md:hidden">
                  Reported lifecycle
                </span>
                {run.report_state === 'verified'
                  ? run.lifecycle_status?.replaceAll('_', ' ')
                  : run.report_state === 'invalid'
                    ? 'Report could not be verified'
                    : 'Report not available'}
                {run.reported_at ? (
                  <time
                    className="mt-1 block text-xs text-muted-foreground"
                    dateTime={run.reported_at}
                    title={run.reported_at}
                  >
                    {timestamps.format(new Date(run.reported_at))} UTC
                  </time>
                ) : null}
                {run.report_state === 'verified' && run.approval ? (
                  <ApprovalSummary
                    approval={run.approval}
                    onReview={onReview ? () => onReview(run) : undefined}
                  />
                ) : null}
              </div>
              <div role="cell" className="min-w-0">
                <Link
                  to="/pipelines/$jobName"
                  params={{ jobName: run.job_id }}
                  search={{ env: data.env }}
                  className="block break-all text-sm text-primary underline-offset-4 hover:underline"
                >
                  {run.job_id}
                </Link>
                <Mono
                  className="mt-1 block break-all text-xs text-muted-foreground"
                  title={`Run ${run.run_id}`}
                >
                  {run.run_id}
                </Mono>
              </div>
            </div>
          ))}
        </div>
      )}
      <p className="mt-4 mb-0 max-w-3xl text-xs text-muted-foreground">
        Observations matched by orchestrator code location and WAP launch tags.
        Lifecycle reports require a matching digest-verified launch manifest.
        Promotion and cleanup stay with the WAP workflow; runs held for approval
        publish once someone approves them.
      </p>
    </>
  )
}

export function WapRuns({ env }: { env: Env }) {
  const [state, setState] = React.useState<LoadState>({ status: 'loading' })
  const [reviewing, setReviewing] = React.useState<WapRun>()
  const [revision, refresh] = React.useReducer((value: number) => value + 1, 0)
  React.useEffect(() => {
    let current = true
    setState({ status: 'loading' })
    getWapRuns({ data: { env } })
      .then((data) => {
        if (current) setState({ status: 'ready', data })
      })
      .catch((error: unknown) => {
        if (current)
          setState({
            status: 'error',
            message:
              error instanceof Error
                ? error.message
                : 'WAP observations could not be loaded.',
          })
      })
    return () => {
      current = false
    }
  }, [env, revision])
  return (
    <section aria-label="Write-Audit-Publish" className="px-4 py-5 lg:px-7">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="m-0 text-lg font-semibold">Write-Audit-Publish</h2>
        <Button
          variant="outline"
          disabled={state.status === 'loading'}
          onClick={refresh}
        >
          <RefreshCwIcon />
          {state.status === 'error' ? 'Retry' : 'Refresh'}
        </Button>
      </div>
      {state.status === 'loading' ? (
        <p role="status" className="text-sm text-muted-foreground">
          Loading WAP observations…
        </p>
      ) : state.status === 'error' ? (
        <p role="alert" className="text-sm text-bad-text">
          {state.message}
        </p>
      ) : (
        <WapObservations data={state.data} onReview={setReviewing} />
      )}
      {reviewing ? (
        <ApprovalDialog
          env={env}
          run={reviewing}
          onClose={() => setReviewing(undefined)}
          onDecided={refresh}
        />
      ) : null}
    </section>
  )
}

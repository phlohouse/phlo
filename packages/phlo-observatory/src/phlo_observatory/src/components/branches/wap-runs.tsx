/** Runs that write to a private copy and are checked before they change the live tables. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { ShieldCheckIcon } from 'lucide-react'
import { decideWapApproval, getWapRuns } from '@/lib/data/api/branches'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { JobName } from '@/components/pipelines/job-name'
import { counted, listed, number, sentence, tableName } from '@/lib/words'
import { stateLabel } from '@/components/activity/run-list'
import { ActionButton } from '@/components/phlo/action-button'
import { Mono } from '@/components/phlo/status'
import { stateOf } from '@/components/pipelines/jobs'
import { ActionGroup } from '@/components/ui/action-group'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Label } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  Block,
  ListPad,
  PickHeader,
  Split,
  usePicked,
} from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { MarkTone } from '@/components/ui/marks'
import type { Column } from '@/components/ui/table'
import type { Env } from '@/lib/data/types'

type WapPage = Awaited<ReturnType<typeof getWapRuns>>
type WapRun = WapPage['items'][number]
type Approval = NonNullable<WapRun['approval']>
const copies = {
  present: 'It is still there',
  absent: 'It is gone',
  unknown: 'phlo could not look',
  not_applicable: 'Kept as a snapshot, not as a branch',
}

function requirement(item: string) {
  if (item === 'wap.require_approval') return 'the whole project'
  if (item === 'approval_policy_unavailable')
    return 'a table whose rules phlo can’t read'
  return item.replace(/^asset:/, '')
}

const underWay = { says: 'Not live yet', tone: 'now' } as const
const stages: Partial<Record<string, { says: string; tone: MarkTone }>> = {
  planned: underWay,
  branch_created: underWay,
  submitted: underWay,
  launched: underWay,
  promotion_pending: underWay,
  promoted: { says: 'Live', tone: 'ok' },
  cleanup_complete: { says: 'Live', tone: 'ok' },
  failed: { says: 'Failed', tone: 'bad' },
  promotion_failed: { says: 'Could not go live', tone: 'bad' },
  launch_rejected: { says: 'Did not start', tone: 'bad' },
  discarded: { says: 'Thrown away', tone: 'none' },
}

type Standing = { says: string; tone: MarkTone }

function approvalStands(approval: Approval): Standing | undefined {
  if (approval.state === 'awaiting')
    return {
      says: approval.stale ? 'Waits for approval again' : 'Waits for approval',
      tone: 'warn',
    }
  return approval.state === 'rejected'
    ? { says: 'Rejected', tone: 'bad' }
    : undefined
}

/** How far a run got on its way to the live tables, and how sure phlo is of it. */
function standing(run: WapRun): Standing {
  const failed = run.status === 'FAILURE'
  if (run.report_state === 'invalid')
    return { says: 'Report can’t be trusted', tone: 'bad' }
  if (run.report_state === 'missing')
    return { says: 'No report', tone: failed ? 'bad' : 'none' }
  const decided = run.approval && approvalStands(run.approval)
  if (decided) return decided
  const stage = run.lifecycle_status ?? 'not known'
  const known = stages[stage]
  if (failed && known?.tone !== 'ok' && known?.tone !== 'bad')
    return { says: 'Failed', tone: 'bad' }
  if (known) return known
  // The next look of the orchestrator takes an approved copy live.
  return run.approval?.state === 'approved'
    ? { says: 'Approved, not live yet', tone: 'now' }
    : { says: sentence(stage.replaceAll('_', ' ')), tone: 'none' }
}

function decisionKey(env: string, run: WapRun, decision: string) {
  const storageKey = `phlo:wap:${env}:${run.logical_run_id}:${run.approval?.candidate}:${decision}`
  const existing = sessionStorage.getItem(storageKey)
  if (existing) return existing
  const key = crypto.randomUUID()
  sessionStorage.setItem(storageKey, key)
  return key
}

function ApprovalDialog({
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
            Change the live tables?
          </DialogTitle>
        </DialogHeader>
        <DialogBody>
          <p className="m-0 text-[13px] text-muted-foreground">
            The checks passed on this private copy of <Mono>{nameOf(run)}</Mono>
            . The live tables change once someone approves it. If the copy
            changes, someone has to approve it again.
          </p>
          <Facts
            items={[
              [
                'The copy',
                <Mono key="copy" title={candidate}>
                  {candidate.slice(0, 12)}
                </Mono>,
              ],
              [
                'Asked for by',
                approval.required_by.map(requirement).join(', '),
              ],
              ...(run.partition ? [['Part', run.partition] as const] : []),
            ]}
          />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="wap-approval-reason">
              Why? You have to say it to reject.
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
            phlo keeps your name, the time and what you wrote with the run.
          </p>
          {error ? <Said tone="bad">{error}</Said> : null}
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
              Approve
            </ActionButton>
          </ActionGroup>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** What a run was for. Its copy has a name that only phlo reads. */
const nameOf = (run: WapRun) =>
  run.tables.length ? listed(run.tables.map(tableName)) : run.staging_ref

const columns = (
  zone: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<WapRun>> => [
  {
    key: 'tables',
    head: 'Tables',
    title: (run) => run.tables.join(', ') || run.staging_ref,
    className: '@max-two/page:w-full',
    cell: (run) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={standing(run).tone} />
        <RowButton
          onClick={() => onPick(run.run_id)}
          aria-current={run.run_id === picked ? 'true' : undefined}
          className="font-mono text-[12.5px]"
        >
          {nameOf(run)}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'partition',
    head: 'Part',
    width: '104px',
    kind: 'code',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: (run) => run.partition ?? undefined,
    cell: (run) => run.partition ?? '',
  },
  {
    key: 'state',
    head: 'How far it is',
    width: '150px',
    className: 'text-muted-foreground',
    cell: (run) => standing(run).says,
  },
  {
    key: 'when',
    head: 'Started',
    width: '106px',
    className: 'text-muted-foreground',
    cell: (run) => dayAndClock(run.created_at, zone),
  },
]

export function WapObservations({
  data,
  zone,
  onReview,
}: {
  data: WapPage
  zone: string
  onReview?: (run: WapRun) => void
}) {
  const [pick, setPick] = React.useState<string>()
  const picking = usePicked(data.items, (run) => run.run_id, pick, setPick)
  return (
    <Split
      name="checked-first"
      side="detail"
      picked={pick !== undefined}
      list={
        <>
          {data.catalog_available ? null : (
            <Said tone="warn" className="border-b border-line px-3 py-1.5">
              phlo could not read the list of branches, so it can’t say which
              copies are gone.
            </Said>
          )}
          <DataTable
            label="Runs that are checked first"
            frameless
            stacks
            rows={data.items}
            rowKey={(run) => run.run_id}
            isSelected={(run) => run.run_id === picking.id}
            columns={columns(zone, picking.id, setPick)}
            empty={`None of the last ${counted(data.scanned_runs, 'run')} wrote to a private copy first.`}
          />
          <Said className="px-3 py-2">
            These runs write to a private copy, check it, and only then change
            the live tables. A run that worked has not always changed them: look
            at how far it is.
            {data.scan_limited
              ? ` phlo looked at the last ${number(data.scan_limit)} runs, so older ones are not here.`
              : ''}
          </Said>
        </>
      }
      detail={
        picking.row ? (
          <RunPane
            key={picking.row.run_id}
            env={data.env}
            run={picking.row}
            zone={zone}
            onReview={onReview}
            previous={picking.previous}
            next={picking.next}
            onBack={() => setPick(undefined)}
          />
        ) : undefined
      }
    />
  )
}

function RunPane({
  env,
  run,
  zone,
  onReview,
  ...steps
}: Steps & {
  env: string
  run: WapRun
  zone: string
  onReview?: (run: WapRun) => void
}) {
  const { says, tone } = standing(run)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={tone} />}
        title={nameOf(run)}
        code
        {...steps}
        actions={
          <>
            <Link
              to="/runs/$runId"
              params={{ runId: run.run_id }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Open the run
            </Link>
            {run.approval?.state === 'awaiting' && onReview ? (
              <ActionButton
                operation="v1_wap_approval"
                onClick={() => onReview(run)}
              >
                <ShieldCheckIcon /> Decide
              </ActionButton>
            ) : null}
          </>
        }
      />
      <FactStrip
        items={[
          ['How far it is', says],
          ['The run', stateLabel[stateOf(run)]],
          ...(run.partition ? [['Part', run.partition] as const] : []),
          ['Started', dayAndClock(run.created_at, zone)],
          [
            'Reported',
            run.reported_at ? dayAndClock(run.reported_at, zone) : 'Not yet',
          ],
        ]}
      />
      {run.report_state === 'verified' && run.approval ? (
        <Decision approval={run.approval} zone={zone} />
      ) : null}
      <Block title="Its private copy">
        <Facts
          keyWidth={96}
          items={[
            [
              'Name',
              <Mono key="name" title={run.staging_ref}>
                {run.staging_ref}
              </Mono>,
            ],
            ['Now', copies[run.branch_state]],
            ...(run.catalog_system
              ? [['Kept in', run.catalog_system] as const]
              : []),
            ...(run.branch_hash
              ? [
                  [
                    'Commit',
                    <Mono key="commit" title={run.branch_hash}>
                      {run.branch_hash.slice(0, 12)}
                    </Mono>,
                  ] as const,
                ]
              : []),
            [
              'Made by',
              <Link
                key="job"
                to="/pipelines/$jobName"
                params={{ jobName: run.job_id }}
                search={{ env }}
                className="font-mono text-[12.5px]"
              >
                <JobName id={run.job_id} />
              </Link>,
            ],
          ]}
        />
      </Block>
    </>
  )
}

function Decision({ approval, zone }: { approval: Approval; zone: string }) {
  const waits = approval.state === 'awaiting'
  return (
    <Block title="Approval">
      <Facts
        keyWidth={96}
        items={[
          ['Asked for by', approval.required_by.map(requirement).join(', ')],
          ...(waits
            ? approval.stale
              ? [
                  [
                    'Why again',
                    'It changed after someone approved it.',
                  ] as const,
                ]
              : []
            : [
                [
                  approval.state === 'approved' ? 'Approved by' : 'Rejected by',
                  `${approval.decided_by}${approval.decided_at ? `, ${dayAndClock(approval.decided_at, zone)}` : ''}`,
                ] as const,
              ]),
          ...(approval.reason ? [['Why', approval.reason] as const] : []),
        ]}
      />
    </Block>
  )
}

export function WapRuns({ env }: { env: Env }) {
  const read = useRead(['wap-runs', env], () => getWapRuns({ data: { env } }))
  const [reviewing, setReviewing] = React.useState<WapRun>()
  const router = useRouter()
  const zone = useTimeZone()
  return (
    <>
      {read.value ? (
        <WapObservations
          data={read.value}
          zone={zone}
          onReview={setReviewing}
        />
      ) : (
        <ListPad>
          <Ready read={read} lines={6}>
            {() => null}
          </Ready>
        </ListPad>
      )}
      {reviewing ? (
        <ApprovalDialog
          env={env}
          run={reviewing}
          onClose={() => setReviewing(undefined)}
          onDecided={() => void router.invalidate()}
        />
      ) : null}
    </>
  )
}

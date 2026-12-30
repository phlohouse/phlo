/** Private retained uploads stay discoverable after leaving the upload wizard. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  getUploadHandoff,
  reconcileUploadCandidate,
  reviewUploadCandidate,
} from '@/lib/data/api/upload-candidate'
import {
  ArchiveEvidenceAction,
  EvidenceStatus,
  SourceHandoffPanel,
} from '@/components/phlo/retained-evidence'
import { archiveCsvUpload, reclaimCsvUpload } from '@/lib/data/api/uploads'
import { ActionButton } from '@/components/phlo/action-button'
import { ReclaimAction } from '@/components/phlo/reclaim-action'
import { ActionGroup } from '@/components/ui/action-group'
import {
  Block,
  ListPad,
  PickHeader,
  Split,
  usePicked,
} from '@/components/ui/split'
import { buttonVariants } from '@/components/ui/button'
import { DataTable, RowButton } from '@/components/ui/table'
import { Facts } from '@/components/ui/facts'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { counted, number, sentence } from '@/lib/words'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import { Fold } from '@/components/ui/fold'
import type { Column } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { UploadCandidateReview } from '@/lib/data/api/upload-candidate'
import type { CsvUpload, CsvUploadSummary } from '@/lib/data/api/uploads'

export function UploadInventory({
  env,
  items,
  total,
  archived,
  branches,
  tables,
  onArchived,
  onReclaimed,
}: {
  env: string
  /** A file can be loaded on a branch of its own. */
  branches: boolean
  /** Whether a package can make a table of a file. */
  tables: boolean
  items: Array<CsvUploadSummary>
  total: number
  archived: boolean
  onArchived: (value: boolean) => void
  onReclaimed: () => void
}) {
  const [pick, setPick] = React.useState<string>()
  const zone = useTimeZone()
  const picking = usePicked(items, (item) => item.upload_id, pick, setPick)
  return (
    <Split
      name="uploads"
      side="detail"
      picked={pick !== undefined && picking.row !== undefined}
      list={
        <>
          <ListPad className="border-b border-line">
            <CheckLine
              checked={archived}
              onCheckedChange={(on) => onArchived(on)}
            >
              Show archived files too
            </CheckLine>
          </ListPad>
          <DataTable
            label="Uploaded files"
            frameless
            stacks
            rows={items}
            rowKey={(item) => item.upload_id}
            isSelected={(item) => item.upload_id === picking.id}
            columns={uploadColumns(zone, picking.id, setPick)}
            empty="You have not uploaded a file here."
          />
          <Said className="px-3 py-2">
            {number(items.length)} of {counted(total, 'file')}. Only you see
            them.
          </Said>
        </>
      }
      detail={
        picking.row ? (
          <UploadPane
            key={picking.row.upload_id}
            env={env}
            branches={branches}
            tables={tables}
            upload={picking.row}
            zone={zone}
            onReclaimed={onReclaimed}
            previous={picking.previous}
            next={picking.next}
            onBack={() => setPick(undefined)}
          />
        ) : undefined
      }
    />
  )
}

function uploadState(upload: CsvUploadSummary) {
  if (upload.reclaimed_at) return 'File deleted'
  if (upload.reclaim_started_at) return 'Being deleted'
  if (upload.archived_at) return 'Archived'
  return upload.status === 'retained'
    ? 'Kept'
    : sentence(upload.status.replaceAll('_', ' '))
}

const uploadColumns = (
  zone: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<CsvUploadSummary>> => [
  {
    key: 'file',
    head: 'File',
    title: (upload) => upload.filename,
    className: '@max-two/page:flex-1',
    cell: (upload) => (
      <RowButton
        onClick={() => onPick(upload.upload_id)}
        aria-current={upload.upload_id === picked ? 'true' : undefined}
        className="font-mono text-[12.5px]"
      >
        {upload.filename}
      </RowButton>
    ),
  },
  {
    key: 'state',
    head: 'State',
    width: '112px',
    className: 'text-muted-foreground',
    cell: uploadState,
  },
  {
    key: 'size',
    head: 'Bytes',
    width: '96px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: (upload) => number(upload.byte_count),
  },
  {
    key: 'when',
    head: 'Uploaded',
    width: '116px',
    className: 'text-muted-foreground',
    cell: (upload) => dayAndClock(upload.created_at, zone),
  },
]

function UploadPane({
  env,
  branches,
  tables,
  upload,
  zone,
  onReclaimed,
  ...steps
}: Steps & {
  env: string
  branches: boolean
  /** Whether a package can make a table of a file. */
  tables: boolean
  upload: CsvUploadSummary
  zone: string
  onReclaimed: () => void
}) {
  const gone = Boolean(upload.reclaimed_at || upload.reclaim_started_at)
  return (
    <>
      <PickHeader
        title={upload.filename}
        code
        {...steps}
        actions={
          gone ? null : (
            <>
              {branches ? (
                <Link
                  to="/sources"
                  search={{ env, tab: 'upload', upload: upload.upload_id }}
                  className={buttonVariants({ variant: 'outline' })}
                >
                  Load on a branch
                </Link>
              ) : null}
              {upload.archived_at || !tables ? null : (
                <Link
                  to="/file-tables/new"
                  search={{ env, upload: upload.upload_id }}
                  className={buttonVariants({ variant: 'outline' })}
                >
                  Make a table
                </Link>
              )}
            </>
          )
        }
      >
        {upload.reclaimed_at
          ? 'The file is deleted. What phlo wrote down about it is kept, and the tables are as they were.'
          : gone
            ? 'phlo started to delete the file, so it can’t be opened or put back.'
            : 'phlo keeps the file as you uploaded it.'}
      </PickHeader>
      <Block title="About it">
        <Facts
          keyWidth={104}
          items={[
            ['State', uploadState(upload)],
            ['Uploaded', dayAndClock(upload.created_at, zone)],
            ['Size', `${number(upload.byte_count)} bytes`],
            ...(upload.archived_at
              ? ([
                  [
                    'Archived',
                    `${dayAndClock(upload.archived_at, zone)}. ${upload.archive_reason ?? ''}`,
                  ],
                ] as const)
              : []),
            ...(upload.reclaimed_at
              ? ([
                  [
                    'Deleted',
                    `${dayAndClock(upload.reclaimed_at, zone)}. ${upload.reclaim_reason ?? ''}`,
                  ],
                ] as const)
              : []),
            [
              'Checksum',
              <span key="checksum" className="font-mono text-[12px]">
                {upload.checksum}
              </span>,
            ],
          ]}
        />
      </Block>
      {gone ? (
        <>
          {upload.archived_at && !upload.reclaimed_at ? (
            <ListPad>
              <UploadReclamation
                upload={upload}
                env={env}
                disabled={false}
                onReclaimed={onReclaimed}
              />
            </ListPad>
          ) : null}
          <HistoricalUploadReview env={env} uploadId={upload.upload_id} />
        </>
      ) : null}
    </>
  )
}

function UploadReclamation({
  upload,
  env,
  disabled,
  onReclaimed,
}: {
  upload: CsvUploadSummary
  env: string
  disabled: boolean
  onReclaimed: () => void
}) {
  if (!upload.archived_at || upload.reclaimed_at) return null
  return (
    <ReclaimAction
      identity={upload.upload_id}
      label={
        upload.reclaim_started_at
          ? 'Finish deleting the file'
          : 'Delete the file'
      }
      description="This deletes the file and the rows phlo kept from it, for good. phlo keeps the file’s name, its checksum and what was done with it. Tables that were loaded from it stay as they are."
      operation="v1_csv_upload_reclaim"
      disabled={disabled}
      onReclaim={async (reason) => {
        await reclaimCsvUpload({
          data: {
            env,
            upload_id: upload.upload_id,
            confirmed: true,
            reason,
            expected_checksum: upload.checksum,
          },
        })
        onReclaimed()
      }}
    />
  )
}

export function UploadRetention({
  upload,
  env,
  disabled,
  onChanged,
  onReclaimed,
}: {
  upload: CsvUpload
  env: string
  disabled: boolean
  onChanged: (value: CsvUpload) => void
  onReclaimed: () => void
}) {
  return (
    <div className="grid gap-2">
      <ActionGroup>
        <ArchiveEvidenceAction
          archived={Boolean(upload.archived_at)}
          reason={upload.archive_reason}
          operation="v1_csv_upload_archive"
          disabled={
            disabled ||
            Boolean(upload.reclaimed_at || upload.reclaim_started_at)
          }
          onChange={async (input) => {
            const result = await archiveCsvUpload({
              data: { env, upload_id: upload.upload_id, ...input },
            })
            onChanged({
              ...upload,
              archived_at: result.archived_at,
              archived_by: result.archived_by,
              archive_reason: result.archive_reason,
            })
          }}
        />
        <UploadReclamation
          upload={upload}
          env={env}
          disabled={disabled}
          onReclaimed={onReclaimed}
        />
      </ActionGroup>
      {upload.archived_at ? (
        <Said>
          Archived {new Date(upload.archived_at).toLocaleString()} by{' '}
          {upload.archived_by}. {upload.archive_reason} Bring it back before you
          change its columns or load it.
        </Said>
      ) : null}
    </div>
  )
}

export function HistoricalUploadReview({
  env,
  uploadId,
}: {
  env: string
  uploadId: string
}) {
  const [review, setReview] = React.useState<UploadCandidateReview>()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  async function read(reconcile: boolean) {
    setBusy(true)
    setError('')
    try {
      setReview(
        await (reconcile ? reconcileUploadCandidate : reviewUploadCandidate)({
          data: { env, upload_id: uploadId },
        }),
      )
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'phlo could not read what it kept.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <Block title="What was loaded from it" className="grid gap-2">
      <Said>
        Read what phlo wrote down about loading this file. Neither button loads
        anything or changes a table.
      </Said>
      <ActionGroup>
        <ActionButton
          variant="outline"
          operation="v1_csv_candidate_review"
          disabled={busy}
          onClick={() => void read(false)}
        >
          Read what was kept
        </ActionButton>
        <ActionButton
          variant="outline"
          operation="v1_csv_candidate_reconcile"
          disabled={busy}
          onClick={() => void read(true)}
        >
          Check it again
        </ActionButton>
      </ActionGroup>
      {error ? <Said tone="bad">{error}</Said> : null}
      {review ? (
        <>
          <p className="m-0 break-all font-mono">
            {review.receipt.status} · {review.receipt.candidate_ref} · run{' '}
            {review.receipt.run_id ?? 'Not recorded'}
          </p>
          <EvidenceStatus evidence={review.evidence} />
          {review.reconciliation ? (
            <Said>
              {review.reconciliation.resolution === 'verified_success'
                ? 'It was loaded.'
                : 'phlo can’t tell whether it was loaded.'}{' '}
              {review.reconciliation.reason}
            </Said>
          ) : null}
          {review.preview ? (
            <Fold
              title={
                <>The rows it loaded, {number(review.preview.row_count)}</>
              }
            >
              <pre
                role="region"
                aria-label="Historical snapshot rows"
                tabIndex={0}
                className="max-h-64 max-w-full overflow-auto rounded bg-background p-3"
              >
                {JSON.stringify(review.preview.rows, null, 2)}
              </pre>
            </Fold>
          ) : (
            <p className="m-0 text-muted-foreground">
              phlo can’t show the rows that were loaded from it.
            </p>
          )}
          <SourceHandoffPanel
            operation="v1_csv_candidate_handoff"
            load={() =>
              getUploadHandoff({ data: { env, upload_id: uploadId } })
            }
          />
        </>
      ) : null}
    </Block>
  )
}

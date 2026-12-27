/** Reviewed source bytes flow into a separate candidate, preserving its base ref. */
import * as React from 'react'
import { CheckCircle2Icon } from 'lucide-react'
import {
  getUploadCandidate,
  loadUploadCandidate,
  planUploadCandidate,
  prepareUploadDestination,
  previewUploadCandidate,
} from '@/lib/data/api/upload-candidate'
import { ActionButton } from '@/components/phlo/action-button'
import { Badge } from '@/components/ui/badge'
import { ActionGroup } from '@/components/ui/action-group'
import { DataTable } from '@/components/ui/table'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { Input } from '@/components/ui/input'
import { CheckLine } from '@/components/ui/checkbox'
import { FactGrid } from '@/components/ui/facts'
import { Mono } from '@/components/phlo/status'
import { Labelled } from '@/components/ui/field'
import { Fold } from '@/components/ui/fold'
import { counted } from '@/lib/words'
import type { Column } from '@/components/ui/table'
import type {
  UploadCandidate,
  UploadCandidatePreview,
} from '@/lib/data/api/upload-candidate'
import type { CsvUpload } from '@/lib/data/api/uploads'

function isLoaded(receipt: UploadCandidate | null): boolean {
  return Boolean(
    receipt?.status === 'loaded' &&
    receipt.loaded &&
    receipt.run_id &&
    receipt.snapshot_id &&
    receipt.row_count !== null,
  )
}

function useCandidate({ env, upload }: { env: string; upload: CsvUpload }) {
  const [table, setTable] = React.useState(
    `upload_${upload.upload_id.slice(0, 12)}`,
  )
  const [receipt, setReceipt] = React.useState<UploadCandidate | null>(null)
  const [preview, setPreview] = React.useState<UploadCandidatePreview | null>(
    null,
  )
  const [error, setError] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [checkingDestination, setCheckingDestination] = React.useState(true)
  const identity = { env, upload_id: upload.upload_id }
  const identityKey = `${env}:${upload.upload_id}`
  const currentIdentity = React.useRef(identityKey)
  currentIdentity.current = identityKey
  React.useEffect(() => {
    let live = true
    const matches = (value: UploadCandidate) =>
      value.env === env && value.upload_id === upload.upload_id
    setCheckingDestination(true)
    setReceipt(null)
    setPreview(null)
    setError('')
    setBusy(false)
    setTable(`upload_${upload.upload_id.slice(0, 12)}`)
    void (async () => {
      let value: UploadCandidate
      try {
        value = await getUploadCandidate({
          data: { env, upload_id: upload.upload_id },
        })
      } catch {
        if (live) setCheckingDestination(false)
        return
      }
      if (!live) return
      setCheckingDestination(false)
      if (!matches(value)) {
        setError('phlo answered about another file. Read the page again.')
        return
      }
      setReceipt(value)
      setTable(value.table)
      if (!isLoaded(value)) return
      setBusy(true)
      try {
        const result = await previewUploadCandidate({
          data: { env, upload_id: upload.upload_id },
        })
        if (!live) return
        if (!matches(result.receipt))
          throw new Error(
            'phlo answered about another file. Read the page again.',
          )
        setReceipt(result.receipt)
        setPreview(isLoaded(result.receipt) ? result : null)
      } catch (cause) {
        if (live)
          setError(
            cause instanceof Error
              ? cause.message
              : 'The rows could not be read. Try again.',
          )
      } finally {
        if (live) setBusy(false)
      }
    })()
    return () => {
      live = false
    }
  }, [env, upload.upload_id])
  function accept(value: UploadCandidate) {
    if (value.env !== env || value.upload_id !== upload.upload_id)
      throw new Error('phlo answered about another file. Read the page again.')
    setReceipt(value)
  }
  async function action(work: () => Promise<UploadCandidate>) {
    setBusy(true)
    setError('')
    try {
      const result = await work()
      if (currentIdentity.current !== identityKey) return
      accept(result)
      setPreview(null)
    } catch (cause) {
      if (currentIdentity.current === identityKey)
        setError(cause instanceof Error ? cause.message : 'That did not work.')
    } finally {
      if (currentIdentity.current === identityKey) setBusy(false)
    }
  }
  async function readback() {
    setBusy(true)
    setError('')
    try {
      const result = await previewUploadCandidate({ data: identity })
      if (currentIdentity.current !== identityKey) return
      accept(result.receipt)
      setPreview(isLoaded(result.receipt) ? result : null)
    } catch (cause) {
      if (currentIdentity.current !== identityKey) return
      setError(
        cause instanceof Error ? cause.message : 'The rows could not be read.',
      )
      try {
        const result = await getUploadCandidate({ data: identity })
        if (currentIdentity.current === identityKey) accept(result)
      } catch {
        /* Keep the last verified receipt visible. */
      }
    } finally {
      if (currentIdentity.current === identityKey) setBusy(false)
    }
  }
  return {
    table,
    setTable,
    receipt,
    preview,
    error,
    busy,
    checkingDestination,
    action,
    readback,
  }
}

type CandidateState = ReturnType<typeof useCandidate>
type DestinationProps = { env: string; upload: CsvUpload; dirty: boolean }

function stageHeading(receipt: UploadCandidate | null) {
  if (isLoaded(receipt)) return 'The table is loaded'
  if (!receipt || receipt.status === 'preparing') return 'Load it on a branch'
  const headings = {
    queued: 'Waiting to load',
    running: 'Loading',
    failed: 'The load failed',
    prepared: 'Ready to load',
    planned: 'Ready to load',
    loaded: 'See how the load is doing',
  }
  return headings[receipt.status]
}
function refreshLabel(busy: boolean, completed: boolean) {
  if (completed) return busy ? 'Reading the rows…' : 'Read the rows again'
  return busy ? 'Looking…' : 'See how the load is doing'
}

export function CsvDestination(props: DestinationProps) {
  return (
    <CsvDestinationPanel
      key={`${props.env}:${props.upload.upload_id}`}
      {...props}
    />
  )
}

function CsvDestinationPanel({ env, upload, dirty }: DestinationProps) {
  const state = useCandidate({ env, upload })
  const { receipt, preview, error, busy, checkingDestination, readback } = state
  const completed = isLoaded(receipt)
  const valid = upload.status === 'reviewed' && !dirty
  return (
    <section
      className="min-w-0 max-w-full space-y-5 rounded-xl border border-line p-5"
      aria-label="Load it on a branch"
      aria-busy={busy || checkingDestination}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Heading level={2} className="flex items-center gap-2">
          {completed ? (
            <CheckCircle2Icon
              aria-hidden="true"
              className="size-5 text-ok-ink"
            />
          ) : null}
          {stageHeading(receipt)}
        </Heading>
        <Badge variant={completed ? 'ok' : 'neutral'}>On a branch</Badge>
      </div>
      <CandidateStage state={state} env={env} upload={upload} valid={valid} />
      {error ? (
        <Notice tone="bad" as="p">
          {error}
        </Notice>
      ) : null}
      {!checkingDestination && receipt?.run_id ? (
        <ActionButton
          operation="v1_csv_candidate_preview"
          variant="outline"
          disabled={busy}
          onClick={() => void readback()}
        >
          {refreshLabel(busy, completed)}
        </ActionButton>
      ) : null}
      {completed && preview ? (
        <CandidatePreview preview={preview} upload={upload} />
      ) : null}
      {receipt ? (
        <CandidateEvidence receipt={receipt} preview={preview} />
      ) : null}
    </section>
  )
}

function CandidateStage({
  state,
  env,
  upload,
  valid,
}: {
  state: CandidateState
  env: string
  upload: CsvUpload
  valid: boolean
}) {
  const { receipt, checkingDestination, busy, action } = state
  if (checkingDestination) return <Said>Looking for its table…</Said>
  if (isLoaded(receipt) && receipt)
    return (
      <div className="space-y-2">
        <p className="text-[13px]">
          <strong>{counted(receipt.row_count ?? 0, 'row')}</strong> in{' '}
          <span className="break-all font-mono">{receipt.relation}</span>.
        </p>
        <BaseReference receipt={receipt} />
      </div>
    )
  if (!receipt || receipt.status === 'preparing')
    return (
      <DestinationSetup state={state} env={env} upload={upload} valid={valid} />
    )
  return (
    <CandidateProgress
      receipt={receipt}
      upload={upload}
      busy={busy}
      valid={valid}
      action={action}
      env={env}
    />
  )
}

function DestinationSetup({
  state,
  env,
  upload,
  valid,
}: {
  state: CandidateState
  env: string
  upload: CsvUpload
  valid: boolean
}) {
  const { table, setTable, busy, receipt, action } = state
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted-foreground">
        phlo makes a new table on a branch of its own. The columns can’t be
        changed after this. Nobody else’s tables change, and nothing is merged.
      </p>
      <Labelled label="Call the table" className="max-w-lg">
        <Input
          aria-label="Call the table"
          value={table}
          disabled={busy || Boolean(receipt)}
          onChange={(event) => setTable(event.target.value)}
          pattern="[a-z][a-z0-9_]{0,62}"
          className="w-full font-mono"
        />
      </Labelled>
      <ActionButton
        operation="v1_csv_destination"
        disabled={!valid || busy || !/^[a-z][a-z0-9_]{0,62}$/.test(table)}
        onClick={() =>
          void action(() =>
            prepareUploadDestination({
              data: {
                env,
                upload_id: upload.upload_id,
                expected_version: upload.version,
                table,
              },
            }),
          )
        }
      >
        {busy ? 'Making it…' : 'Make the table on a branch'}
      </ActionButton>
      {!valid ? (
        <p className="text-[13px] text-muted-foreground">
          Check all rows first. Every value has to fit its column.
        </p>
      ) : null}
    </div>
  )
}

function BaseReference({ receipt }: { receipt: UploadCandidate }) {
  return (
    <p className="text-[13px] text-muted-foreground">
      The branch <Mono>{receipt.base_ref}</Mono>{' '}
      {receipt.main_unchanged === true
        ? 'is as it was.'
        : receipt.main_unchanged === false
          ? 'changed since, but not by this load.'
          : 'was not looked at since.'}{' '}
      The new table is only on its own branch until someone merges it.
    </p>
  )
}

function CandidateProgress({
  receipt,
  env,
  upload,
  busy,
  valid,
  action,
}: {
  receipt: UploadCandidate
  env: string
  upload: CsvUpload
  busy: boolean
  valid: boolean
  action: (work: () => Promise<UploadCandidate>) => Promise<void>
}) {
  const waiting = receipt.status === 'queued' || receipt.status === 'running'
  return (
    <div className="space-y-4">
      <FactGrid
        className="@min-[40rem]/page:grid-cols-2"
        items={[
          ['Table', <Mono>{receipt.relation}</Mono>],
          ['Branched from', <Mono>{receipt.base_ref}</Mono>],
        ]}
      />
      {waiting ? (
        <Said>
          {receipt.status === 'queued'
            ? 'The load is waiting for its turn.'
            : 'The load is running.'}{' '}
          Look again in a moment to see the rows.
        </Said>
      ) : receipt.status === 'failed' ? (
        <p className="text-[13px] text-bad-ink">
          The last try failed. phlo does not try again by itself.
        </p>
      ) : (
        <p className="text-[13px] text-muted-foreground">
          {receipt.plan_hash
            ? 'phlo is ready to load it.'
            : 'The table is there, still empty.'}{' '}
          The load changes only this branch.
        </p>
      )}
      <CandidateActions
        receipt={receipt}
        env={env}
        upload={upload}
        busy={busy}
        valid={valid}
        action={action}
      />
      {receipt.status === 'planned' && receipt.plan_hash ? (
        <p className="text-[13px]">
          One table
          {upload.row_count !== null
            ? `, ${counted(upload.row_count, 'row')}`
            : ''}
        </p>
      ) : null}
      {!valid && receipt.status === 'planned' ? (
        <p className="text-[13px] text-muted-foreground">
          Check all rows first. Every value has to fit its column.
        </p>
      ) : null}
    </div>
  )
}

function CandidateActions({
  receipt,
  env,
  upload,
  busy,
  valid,
  action,
}: {
  receipt: UploadCandidate
  env: string
  upload: CsvUpload
  busy: boolean
  valid: boolean
  action: (work: () => Promise<UploadCandidate>) => Promise<void>
}) {
  const identity = { env, upload_id: upload.upload_id }
  return (
    <>
      {' '}
      {['prepared', 'planned', 'failed'].includes(receipt.status) ? (
        <ActionGroup controlsClassName="gap-3">
          <ActionButton
            operation="v1_csv_candidate_plan"
            variant="outline"
            disabled={busy}
            onClick={() =>
              void action(() => planUploadCandidate({ data: identity }))
            }
          >
            {receipt.status === 'failed'
              ? 'Get ready to try again'
              : receipt.plan_hash
                ? 'Get ready again'
                : 'Get ready to load'}
          </ActionButton>
          {receipt.status === 'planned' && receipt.plan_hash ? (
            <ActionButton
              operation="v1_csv_candidate_load"
              disabled={busy || !valid}
              onClick={() =>
                void action(() =>
                  loadUploadCandidate({
                    data: {
                      ...identity,
                      expected_version: receipt.review_version,
                      recipe_digest: receipt.recipe_digest,
                      plan_hash: receipt.plan_hash!,
                      confirmed: true,
                      idempotency_key: `csv-${upload.upload_id}-${receipt.recipe_digest.slice(0, 16)}`,
                      retry_of_run_id: receipt.attempts.at(-1)?.run_id ?? null,
                    },
                  }),
                )
              }
            >
              {receipt.attempts.length
                ? 'Try the load again'
                : 'Load it on the branch'}
            </ActionButton>
          ) : null}
        </ActionGroup>
      ) : null}
    </>
  )
}

function CandidateEvidence({
  receipt,
  preview,
}: {
  receipt: UploadCandidate
  preview: UploadCandidatePreview | null
}) {
  const fields = [
    ['Branch', receipt.candidate_ref],
    ['Commit of the branch', receipt.candidate_hash],
    ['Commit it branched from', receipt.base_hash],
    ['Run ID', receipt.run_id],
    ['Snapshot ID', receipt.snapshot_id],
    ['Query ID', preview?.query_id],
    ['Plan hash', receipt.plan_hash],
    ['Job', receipt.job_name],
    ['Job snapshot ID', receipt.job_snapshot_id],
    ['Launch ref hash', receipt.launch_ref_hash],
    ['Asset', receipt.asset_id],
    ['Review version', receipt.review_version],
    ['Recipe digest', receipt.recipe_digest],
    ['Source checksum', receipt.checksum],
    ['Contract digest', receipt.contract_digest],
    ['Source digest', receipt.source_digest],
    ['Reviewed by', receipt.actor],
  ]
  return (
    <div className="space-y-3 border-t border-line pt-4 text-xs">
      <Fold title="What phlo wrote down">
        <FactGrid
          className="mt-4 @min-[40rem]/page:grid-cols-2"
          items={fields
            .filter(([, value]) => value !== null && value !== undefined)
            .map(([label, value]) => [label, <Mono>{value}</Mono>] as const)}
        />
      </Fold>
      {receipt.attempts.length ? (
        <Fold title={<>Earlier tries ({receipt.attempts.length})</>}>
          <ul className="mt-4 space-y-4">
            {receipt.attempts.map((attempt) => (
              <li key={attempt.run_id} className="space-y-2">
                <p className="font-medium">{attempt.status}</p>
                <FactGrid
                  className="@min-[40rem]/page:grid-cols-2"
                  items={Object.entries(attempt)
                    .filter(([name]) => name !== 'status')
                    .map(
                      ([name, value]) =>
                        [
                          name.replaceAll('_', ' '),
                          <Mono>{value}</Mono>,
                        ] as const,
                    )}
                />
              </li>
            ))}
          </ul>
        </Fold>
      ) : null}
    </div>
  )
}

function CandidatePreview({
  preview,
  upload,
}: {
  preview: UploadCandidatePreview
  upload: CsvUpload
}) {
  const [showTechnical, setShowTechnical] = React.useState(false)
  const reviewedNames = new Set(
    upload.output_columns?.length
      ? upload.output_columns.map((column) => column.name)
      : upload.columns.flatMap((column) => [
          column.name,
          ...(column.qualifiers
            ? [column.qualifiers.value_name, column.qualifiers.flag_name]
            : []),
        ]),
  )
  const userColumns = preview.columns.filter((name) => reviewedNames.has(name))
  const columns = showTechnical
    ? [
        ...userColumns,
        ...preview.columns.filter((name) => !reviewedNames.has(name)),
      ]
    : userColumns
  const technicalCount = preview.columns.length - userColumns.length
  return (
    <div className="min-w-0 max-w-full space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Heading level={3}>The rows in it</Heading>
        {technicalCount > 0 ? (
          <CheckLine
            checked={showTechnical}
            onCheckedChange={(on) => setShowTechnical(on)}
          >
            Show phlo’s own columns ({technicalCount})
          </CheckLine>
        ) : null}
      </div>
      {columns.length ? (
        <DataTable
          label="The rows in it"
          rows={preview.rows}
          columns={columns.map(
            (name): Column<(typeof preview.rows)[number]> => ({
              key: name,
              head: name,
              title: (row) =>
                row[name] === null ? 'empty' : String(row[name]),
              cell: (row) =>
                row[name] === null ? (
                  <span className="text-faint">empty</span>
                ) : (
                  String(row[name])
                ),
            }),
          )}
        />
      ) : (
        <p className="text-[13px] text-muted-foreground">
          None of the file’s columns are here. Show phlo’s own columns to see
          the others.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        Showing {preview.rows.length.toLocaleString()} of{' '}
        {counted(preview.row_count, 'row')}.
      </p>
    </div>
  )
}

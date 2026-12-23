/** Retained-file inspection followed by a reviewed, separate candidate load. */
import * as React from 'react'
import { CheckCircle2Icon, FileSpreadsheetIcon, UploadIcon } from 'lucide-react'
import {
  getCsvUpload,
  retainCsvUpload,
  reviewCsvUpload,
} from '@/lib/data/api/uploads'
import { ActionButton } from '@/components/phlo/action-button'
import { Badge } from '@/components/ui/badge'
import { CsvDestination } from '@/components/sources/csv-destination'
import { CsvColumnAssistance } from '@/components/sources/csv-column-assistance'
import {
  HistoricalUploadReview,
  UploadRetention,
} from '@/components/sources/upload-history'
import { DataTable } from '@/components/ui/table'
import { Select } from '@/components/ui/select'
import { FileInput, Input } from '@/components/ui/input'
import { Checkbox } from '@/components/ui/checkbox'
import { cn } from '@/lib/utils'
import { Notice, Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { SidePanel } from '@/components/ui/side'
import { FactGrid } from '@/components/ui/facts'
import { Mono } from '@/components/phlo/status'
import type { Column } from '@/components/ui/table'
import type { CsvUpload, UploadColumn } from '@/lib/data/api/uploads'

export function CsvUploadReview({
  env,
  initial,
  onRetained,
  onReclaimed,
}: {
  env: string
  initial: CsvUpload | null
  onRetained: (id: string) => void
  onReclaimed?: () => void
}) {
  const [upload, setUpload] = React.useState(initial)
  const [showFilePicker, setShowFilePicker] = React.useState(!initial)
  const filePickerId = React.useId()
  const [columns, setColumns] = React.useState<Array<UploadColumn>>(
    initial?.columns ?? [],
  )
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  const dirty =
    JSON.stringify(columns) !== JSON.stringify(upload?.columns ?? [])
  function accept(result: CsvUpload) {
    setUpload(result)
    setColumns(result.columns)
    setError('')
  }
  async function retain(form: FormData) {
    setBusy(true)
    setError('')
    try {
      form.set('env', env)
      const result = await retainCsvUpload({ data: form })
      accept(result)
      setShowFilePicker(false)
      onRetained(result.upload_id)
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'The file could not be retained.',
      )
    } finally {
      setBusy(false)
    }
  }
  async function validate() {
    if (!upload) return
    setBusy(true)
    setError('')
    try {
      accept(
        await reviewCsvUpload({
          data: {
            env,
            upload_id: upload.upload_id,
            expected_version: upload.version,
            columns,
          },
        }),
      )
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'Column review failed. Reload the retained review before retrying.',
      )
    } finally {
      setBusy(false)
    }
  }
  async function reload() {
    if (!upload) return
    setBusy(true)
    setError('')
    try {
      accept(await getCsvUpload({ data: { env, upload_id: upload.upload_id } }))
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'Retained file verification failed.',
      )
    } finally {
      setBusy(false)
    }
  }
  function update(index: number, patch: Partial<UploadColumn>) {
    setColumns((previous) =>
      previous.map((column, position) =>
        position === index ? { ...column, ...patch } : column,
      ),
    )
  }
  return (
    <div className="grid min-h-0 min-w-0 w-full max-w-full flex-1 grid-cols-[minmax(0,1fr)] overflow-y-auto lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 max-w-full space-y-5 p-5">
        <UploadSteps retained={Boolean(upload)} />
        {upload ? (
          <UploadSummary
            upload={upload}
            dirty={dirty}
            busy={busy || Boolean(upload.archived_at)}
            expanded={showFilePicker}
            pickerId={filePickerId}
            onReplace={() => setShowFilePicker((value) => !value)}
          />
        ) : null}
        {showFilePicker ? (
          <RetainCsvForm
            upload={upload}
            busy={busy}
            id={filePickerId}
            onRetain={retain}
          />
        ) : null}
        {error ? (
          <Notice tone="bad" as="p">
            {error}
          </Notice>
        ) : null}
        {upload ? (
          <>
            <UploadRetention
              upload={upload}
              env={env}
              disabled={busy || dirty}
              onChanged={accept}
              onReclaimed={() => {
                setUpload(null)
                setColumns([])
                onReclaimed?.()
              }}
            />
            {upload.archived_at ? (
              <UploadPreview upload={upload} />
            ) : upload.parse_errors.length ? (
              <Notice tone="warn" className="space-y-2">
                {upload.parse_errors.map((message) => (
                  <p key={message}>{message}</p>
                ))}
                <p>
                  Replace the file to continue. Its original bytes remain
                  retained.
                </p>
              </Notice>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <Heading level={2}>Check columns</Heading>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Start with the original text. Choose types explicitly;
                      validation checks every row.
                    </p>
                  </div>
                  <ActionButton
                    operation="v1_csv_upload_review"
                    disabled={busy}
                    onClick={() => void validate()}
                  >
                    Validate all {upload.row_count?.toLocaleString()} rows
                  </ActionButton>
                </div>
                {dirty ? (
                  <Said tone="warn">
                    Unsaved column choices. The preview shows the saved review
                    until you validate all rows.
                  </Said>
                ) : null}
                <CsvColumnAssistance
                  upload={upload}
                  columns={columns}
                  busy={busy}
                  onChange={update}
                />
                <details className="min-w-0 max-w-full rounded-lg border border-line">
                  <summary className="cursor-pointer px-3 py-2 text-xs font-medium hover:bg-raised">
                    Edit all columns
                  </summary>
                  <DataTable
                    label="Column choices"
                    frameless
                    rows={columns}
                    rowKey={(column) => column.column}
                    columns={[
                      {
                        key: 'original',
                        head: 'Original column',
                        kind: 'code',
                        cell: (column) => column.column,
                      },
                      {
                        key: 'name',
                        head: 'Name as reviewed',
                        cell: (column, index) => (
                          <Input
                            aria-label={`Name for ${column.column}`}
                            disabled={busy}
                            value={column.name}
                            onChange={(event) =>
                              update(index, { name: event.target.value })
                            }
                            className="h-8 w-40 font-mono text-xs"
                          />
                        ),
                      },
                      {
                        key: 'type',
                        head: 'Type',
                        cell: (column, index) => (
                          <Select
                            aria-label={`Type for ${column.column}`}
                            disabled={busy}
                            className="h-8 w-36"
                            value={column.type}
                            onValueChange={(type) =>
                              update(index, {
                                type,
                                qualifiers:
                                  type === 'string' ? column.qualifiers : null,
                              })
                            }
                            options={columnTypes}
                          />
                        ),
                      },
                      {
                        key: 'nullable',
                        head: 'Nullable',
                        cell: (column, index) => (
                          <Checkbox
                            aria-label={`Nullable ${column.column}`}
                            disabled={busy}
                            checked={column.nullable}
                            onCheckedChange={(nullable) =>
                              update(index, { nullable })
                            }
                          />
                        ),
                      },
                      {
                        key: 'dates',
                        head: 'Date format',
                        cell: (column, index) => (
                          <Select
                            aria-label={`Date format for ${column.column}`}
                            disabled={busy || column.type !== 'date'}
                            className="h-8 w-52"
                            value={column.date_format}
                            onValueChange={(date_format) =>
                              update(index, { date_format })
                            }
                            options={dateFormats}
                          />
                        ),
                      },
                    ]}
                  />
                </details>
                <UploadValidationErrors upload={upload} />
                <UploadPreview upload={upload} />
                <CsvDestination env={env} upload={upload} dirty={dirty} />
              </>
            )}
            <ActionButton
              variant="outline"
              disabled={busy}
              onClick={() => void reload()}
            >
              Reload retained review
            </ActionButton>
            <HistoricalUploadReview
              key={JSON.stringify([env, upload.upload_id, upload.archived_at])}
              env={env}
              uploadId={upload.upload_id}
            />
          </>
        ) : null}
      </div>
      <UploadSidebar upload={upload} />
    </div>
  )
}
type UploadRow = CsvUpload['raw_rows'][number]

const columnTypes: Array<{ value: UploadColumn['type']; label: string }> = [
  { value: 'string', label: 'Keep as text' },
  { value: 'integer', label: 'integer' },
  { value: 'number', label: 'number' },
  { value: 'boolean', label: 'boolean' },
  { value: 'date', label: 'date' },
]
const dateFormats: Array<{
  value: UploadColumn['date_format']
  label: string
}> = [
  { value: 'iso', label: 'ISO · YYYY-MM-DD' },
  { value: 'day_first', label: 'Day first · UK + ISO' },
  { value: 'month_first', label: 'Month first · US + ISO' },
]

function UploadSteps({ retained }: { retained: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-3 text-[13px]">
      <span className="flex items-center gap-1.5">
        {retained ? (
          <CheckCircle2Icon className="size-4 text-ok" />
        ) : (
          <UploadIcon className="size-4" />
        )}
        1 File
      </span>
      <span className={retained ? 'font-medium' : 'text-muted-foreground'}>
        2 Check columns
      </span>
      <span className="text-muted-foreground">3 Destination</span>
      <span className="text-muted-foreground">4 Review and load</span>
    </div>
  )
}
function UploadPreview({ upload }: { upload: CsvUpload }) {
  const output =
    upload.output_columns ??
    upload.columns.map((column) => ({
      name: column.name,
      type: column.type,
      source_column: column.column,
      derived: false,
      nullable: column.nullable,
    }))
  return (
    <section className="min-w-0 max-w-full" aria-labelledby="csv-preview-title">
      <Heading level={2} id="csv-preview-title" className="mb-2">
        First rows · saved review
      </Heading>
      <p className="mb-2 text-xs text-muted-foreground">
        Up to {upload.sample_limit} rows. Invalid values show their original
        text; full-file validation errors are listed above.
      </p>
      <DataTable
        label="First rows"
        rows={upload.raw_rows}
        columns={output.map((column): Column<UploadRow> => {
          const issue = (index: number) =>
            upload.errors.find(
              (item) =>
                item.row === index + 2 && item.column === column.source_column,
            )
          return {
            key: column.name,
            head: `${column.name} (${column.type})`,
            kind: 'code',
            cell: (raw, index) => {
              const wrong = issue(index)
              const value = wrong
                ? column.derived
                  ? null
                  : raw[column.source_column]
                : upload.rows[index]?.[column.name]
              return (
                <span
                  title={
                    wrong?.message ?? `Original: ${raw[column.source_column]}`
                  }
                  className={cn(
                    wrong && 'text-warn-ink',
                    column.derived && 'text-info',
                  )}
                >
                  {value == null ? '—' : String(value)}
                </span>
              )
            },
          }
        })}
      />
    </section>
  )
}

function UploadSidebar({ upload }: { upload: CsvUpload | null }) {
  return (
    <SidePanel>
      <Heading level={2}>Where it goes</Heading>
      <p className="text-muted-foreground">
        The original file is retained as your private draft. After column
        review, choose a new bronze destination and confirm a separate candidate
        load. The base reference changes only through a separate reviewed merge.
      </p>
      {upload ? (
        <>
          <FactGrid
            className="border-t border-line"
            items={[
              ['Retained by', upload.actor],
              ['Environment', upload.env],
              ['SHA-256 of original bytes', <Mono>{upload.checksum}</Mono>],
              [
                'Review',
                upload.reviewed_by
                  ? `Revision ${upload.version} by ${upload.reviewed_by}`
                  : 'Not yet reviewed',
              ],
            ]}
          />
          <p className="rounded-lg bg-sunken p-3 text-xs leading-relaxed text-muted-foreground">
            Every reload and review verifies the retained checksum. Original
            text and file bytes remain available alongside the reviewed preview.
          </p>
        </>
      ) : null}
    </SidePanel>
  )
}
function UploadSummary({
  upload,
  dirty,
  busy,
  expanded,
  pickerId,
  onReplace,
}: {
  upload: CsvUpload
  dirty: boolean
  busy: boolean
  expanded: boolean
  pickerId: string
  onReplace: () => void
}) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-3 rounded-xl border border-line p-3">
      <FileSpreadsheetIcon className="size-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1 basis-48">
        <Heading level={2} size="small" code>
          {upload.filename}
        </Heading>
        <p className="mt-1 text-xs text-muted-foreground">
          {upload.byte_count.toLocaleString()} bytes ·{' '}
          {upload.row_count?.toLocaleString() ?? 'Unparsed'} rows ·{' '}
          {upload.raw_columns.length} columns · revision {upload.version}
        </p>
      </div>
      <Badge
        variant={
          upload.status === 'reviewed'
            ? 'ok'
            : upload.status === 'invalid'
              ? 'warn'
              : 'neutral'
        }
      >
        {dirty
          ? 'Unsaved column choices'
          : upload.status === 'reviewed'
            ? 'Columns validated'
            : upload.status === 'invalid'
              ? 'Needs correction'
              : 'Retained · review needed'}
      </Badge>
      <ActionButton
        size="sm"
        variant="outline"
        disabled={busy}
        aria-expanded={expanded}
        aria-controls={pickerId}
        onClick={onReplace}
      >
        {expanded ? 'Cancel replacement' : 'Replace file'}
      </ActionButton>
    </div>
  )
}

function UploadValidationErrors({ upload }: { upload: CsvUpload }) {
  return upload.error_count ? (
    <Notice tone="warn">
      <p>
        {upload.error_count.toLocaleString()} value errors across the complete
        file. Correct the choices or keep mixed values as text before preparing
        a candidate load.
      </p>
      <ul className="mt-2 max-h-40 list-disc space-y-1 overflow-y-auto pl-4 text-xs">
        {upload.errors.map((item, index) => (
          <li key={index}>
            Record {item.row} · {item.column}: {item.message}
          </li>
        ))}
      </ul>
      {upload.error_count > upload.errors.length ? (
        <p className="mt-2 text-xs">
          Showing the first {upload.errors.length} errors.
        </p>
      ) : null}
    </Notice>
  ) : null
}

function RetainCsvForm({
  upload,
  busy,
  id,
  onRetain,
}: {
  upload: CsvUpload | null
  busy: boolean
  id: string
  onRetain: (form: FormData) => Promise<void>
}) {
  return (
    <form
      id={id}
      className="flex flex-wrap items-center gap-3 rounded-xl border border-line p-4"
      onSubmit={(event) => {
        event.preventDefault()
        void onRetain(new FormData(event.currentTarget))
      }}
    >
      <FileSpreadsheetIcon className="size-5 text-muted-foreground" />
      <label className="flex min-w-0 flex-1 flex-col gap-1.5 text-sm">
        <span>{upload ? 'Replace retained file' : 'Choose a CSV file'}</span>
        <FileInput
          shown
          name="file"
          accept=".csv,text/csv"
          required
          disabled={busy}
        />
      </label>
      <ActionButton operation="v1_csv_upload" type="submit" disabled={busy}>
        {busy ? 'Working…' : upload ? 'Retain replacement' : 'Retain file'}
      </ActionButton>
      <p className="w-full text-xs text-muted-foreground">
        UTF-8 CSV only · up to 10 MiB, 50,000 rows, 100 columns and 500,000
        cells. Retaining the file keeps its original bytes. Loading requires a
        separate reviewed candidate plan below.
      </p>
    </form>
  )
}

/** Retained-file inspection followed by a reviewed, separate candidate load. */
import * as React from 'react'
import { CheckCircle2Icon, FileSpreadsheetIcon } from 'lucide-react'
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
import { typeNames } from '@/lib/file-tables'
import { Select } from '@/components/ui/select'
import { FileInput, Input } from '@/components/ui/input'
import { Checkbox } from '@/components/ui/checkbox'
import { cn } from '@/lib/utils'
import { are, counted } from '@/lib/words'
import { Notice, Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { SidePanel } from '@/components/ui/side'
import { FactGrid } from '@/components/ui/facts'
import { Mono } from '@/components/phlo/status'
import { Fold } from '@/components/ui/fold'
import { Labelled } from '@/components/ui/field'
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
        cause instanceof Error ? cause.message : 'The file could not be kept.',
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
          : 'The columns could not be checked. Read the file again, then try once more.',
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
          : 'The file could not be read again.',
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
    <div className="w-full min-w-0 flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
      <div className="min-w-0 max-w-full space-y-5 p-5 @two/page:flex-1 @two/page:overflow-y-auto">
        <UploadSteps upload={upload} dirty={dirty} />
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
                  Choose another file to go on. phlo keeps this one as it is.
                </p>
              </Notice>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <Heading level={2}>Check columns</Heading>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Say what each column is. phlo then checks every row
                      against it.
                    </p>
                  </div>
                  <ActionButton
                    operation="v1_csv_upload_review"
                    disabled={busy}
                    onClick={() => void validate()}
                  >
                    Check all {upload.row_count?.toLocaleString()} rows
                  </ActionButton>
                </div>
                {dirty ? (
                  <Said tone="warn">
                    You changed the columns. Check all rows to see them that way
                    below.
                  </Said>
                ) : null}
                <CsvColumnAssistance
                  upload={upload}
                  columns={columns}
                  busy={busy}
                  onChange={update}
                />
                <Fold title="Change every column" framed className="max-w-full">
                  <DataTable
                    label="Column choices"
                    frameless
                    rows={columns}
                    rowKey={(column) => column.column}
                    columns={[
                      {
                        key: 'original',
                        head: 'In the file',
                        kind: 'code',
                        cell: (column) => column.column,
                      },
                      {
                        key: 'name',
                        head: 'Name in the table',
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
                        head: 'May be empty',
                        cell: (column, index) => (
                          <Checkbox
                            aria-label={`${column.column} may be empty`}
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
                </Fold>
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
              Read the file again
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
  { value: 'string', label: 'Text' },
  { value: 'integer', label: 'Whole number' },
  { value: 'number', label: 'Number' },
  { value: 'boolean', label: 'Yes or no' },
  { value: 'date', label: 'Date' },
]
const dateFormats: Array<{
  value: UploadColumn['date_format']
  label: string
}> = [
  { value: 'iso', label: 'Year first, 2026-09-24' },
  { value: 'day_first', label: 'Day first, 24/09/2026' },
  { value: 'month_first', label: 'Month first, 09/24/2026' },
]

const steps = ['File', 'Columns', 'Load']

function UploadSteps({
  upload,
  dirty,
}: {
  upload: CsvUpload | null | undefined
  dirty: boolean
}) {
  const checked = upload?.status === 'reviewed' && !dirty
  const at = checked ? 2 : upload ? 1 : 0
  return (
    <ol className="mt-0 flex list-none flex-wrap items-center gap-3 p-0 text-[13px]">
      {steps.map((step, index) => (
        <li
          key={step}
          aria-current={index === at ? 'step' : undefined}
          className={cn(
            'flex items-center gap-1.5',
            index === at ? 'font-medium' : 'text-muted-foreground',
          )}
        >
          {index < at ? <CheckCircle2Icon className="size-4 text-ok" /> : null}
          {index + 1} {step}
        </li>
      ))}
    </ol>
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
        The first rows
      </Heading>
      <p className="mb-2 text-xs text-muted-foreground">
        Up to {upload.sample_limit} rows. A value that does not fit is shown as
        it is in the file.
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
            head: `${column.name} (${typeNames[column.type]})`,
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
    <SidePanel name="upload">
      <Heading level={2}>Where it goes</Heading>
      <p className="text-muted-foreground">
        The file becomes a new table on a branch of its own. The tables that
        others use stay as they are until someone reviews the branch and merges
        it.
      </p>
      {upload ? (
        <>
          <FactGrid
            className="border-t border-line"
            items={[
              ['Environment', upload.env],
              ['Checksum', <Mono>{upload.checksum}</Mono>],
            ]}
          />
          <p className="rounded-lg bg-sunken p-3 text-xs leading-relaxed text-muted-foreground">
            phlo keeps the file as you uploaded it, so you can always go back to
            it.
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
          {upload.row_count?.toLocaleString() ?? 'no readable'} rows ·{' '}
          {upload.raw_columns.length} columns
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
          ? 'Columns changed'
          : upload.status === 'reviewed'
            ? 'Columns are right'
            : upload.status === 'invalid'
              ? 'Needs a change'
              : 'Columns to check'}
      </Badge>
      <ActionButton
        size="sm"
        variant="outline"
        disabled={busy}
        aria-expanded={expanded}
        aria-controls={pickerId}
        onClick={onReplace}
      >
        {expanded ? 'Keep this file' : 'Choose another file'}
      </ActionButton>
    </div>
  )
}

function UploadValidationErrors({ upload }: { upload: CsvUpload }) {
  return upload.error_count ? (
    <Notice tone="warn">
      <p>
        {counted(upload.error_count, 'value')} in the file{' '}
        {are(upload.error_count, 'does', 'do')} not fit. Change what the column
        is, or keep it as text.
      </p>
      <ul className="mt-2 max-h-40 list-disc space-y-1 overflow-y-auto pl-4 text-xs">
        {upload.errors.map((item, index) => (
          <li key={index}>
            Line {item.row}, {item.column}: {item.message}
          </li>
        ))}
      </ul>
      {upload.error_count > upload.errors.length ? (
        <p className="mt-2 text-xs">
          These are the first {upload.errors.length}.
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
      <Labelled
        label={upload ? 'Another CSV file' : 'Choose a CSV file'}
        className="flex-1"
      >
        <FileInput
          shown
          name="file"
          accept=".csv,text/csv"
          required
          disabled={busy}
        />
      </Labelled>
      <ActionButton operation="v1_csv_upload" type="submit" disabled={busy}>
        {busy ? 'Working…' : upload ? 'Use this file' : 'Read the file'}
      </ActionButton>
      <p className="w-full text-xs text-muted-foreground">
        A CSV file in UTF-8, up to 10 MB, 50,000 rows and 100 columns. Nothing
        is loaded yet: you look at the columns first.
      </p>
    </form>
  )
}

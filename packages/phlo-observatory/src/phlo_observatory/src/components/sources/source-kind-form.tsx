/** Renders an installed source kind's declared fields and writes reviewed project files. */
import * as React from 'react'
import type {
  SourceKind,
  SourceKindField,
  SourceWorkflowInput,
} from '@/lib/data/api/sources'
import {
  createSourceWorkflow,
  sourceWorkflowInputSchema,
} from '@/lib/data/api/sources'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

type FieldValue = string | boolean | Array<string>

const controlClass =
  'rounded-md border border-line bg-background px-3 py-2 text-sm'

function fieldValue(field: SourceKindField, form: FormData): FieldValue {
  if (field.field_type === 'checkbox') return form.get(field.name) === 'on'
  const raw = String(form.get(field.name) ?? '').trim()
  if (field.field_type === 'fields')
    return raw
      .split(/[,\n]/)
      .map((item) => item.trim())
      .filter(Boolean)
  return raw
}

function shownValue(field: SourceKindField, value: FieldValue | undefined) {
  if (field.secret) return value ? 'Set' : 'Not set'
  if (Array.isArray(value)) return value.join(', ') || 'None'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  return value || 'Not set'
}

function defaultText(field: SourceKindField) {
  return typeof field.default === 'string' ? field.default : undefined
}

function FieldControl({ field }: { field: SourceKindField }) {
  const common = {
    name: field.name,
    required: field.required,
    'aria-describedby': field.description ? `${field.name}-help` : undefined,
  }
  if (field.field_type === 'checkbox')
    return (
      <input
        type="checkbox"
        {...common}
        required={false}
        defaultChecked={field.default === true}
      />
    )
  if (field.field_type === 'select')
    return (
      <select
        {...common}
        className={controlClass}
        defaultValue={defaultText(field) ?? field.options[0]}
      >
        {field.options.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </select>
    )
  if (field.field_type === 'textarea')
    return (
      <textarea
        {...common}
        className={controlClass}
        rows={3}
        defaultValue={defaultText(field)}
      />
    )
  return (
    <Input
      {...common}
      type={field.secret ? 'password' : 'text'}
      autoComplete="off"
      placeholder={
        field.field_type === 'fields' ? 'id:str, amount:float?' : undefined
      }
      defaultValue={defaultText(field)}
    />
  )
}

export function SourceKindForm({
  kind,
  onClose,
}: {
  kind: SourceKind
  onClose: () => void
}) {
  const [review, setReview] = React.useState<SourceWorkflowInput | null>(null)
  const [error, setError] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [result, setResult] = React.useState<Awaited<
    ReturnType<typeof createSourceWorkflow>
  > | null>(null)
  async function create() {
    if (!review) return
    setBusy(true)
    setError('')
    try {
      setResult(await createSourceWorkflow({ data: review }))
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'Workflow creation failed. Inspect existing project files before retrying.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <section
      className="rounded-xl border border-line bg-card p-5"
      aria-labelledby="source-form-title"
    >
      <div className="mb-3 flex items-center justify-between gap-4">
        <h2 id="source-form-title" className="text-[15px] font-medium">
          {kind.label}
        </h2>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      <p className="mb-4 text-sm text-muted-foreground">
        {kind.description} Files are written by {kind.package} into this
        deployment's project and need project:write permission. Loading data,
        scheduling and branch review are separate steps.
      </p>
      {result ? (
        <div role="status" className="space-y-3 text-sm">
          <h3 className="font-medium">Workflow files created</h3>
          <ul className="list-disc space-y-1 pl-5">
            {result.files.map((file) => (
              <li key={file} className="font-mono text-xs break-all">
                {file}
              </li>
            ))}
          </ul>
          {result.validations.length ? null : (
            <p>
              Not validated: {kind.package} names no files for an installed
              validator to check.
            </p>
          )}
          {result.validations.map((item) => (
            <p key={item.file}>
              {item.valid ? 'Validation passed' : 'Validation failed'}:{' '}
              <code>{item.file}</code>
              {item.errors.length ? ` · ${item.errors.join('; ')}` : ''}
              {item.warnings.length
                ? ` · Review: ${item.warnings.join('; ')}`
                : ''}
            </p>
          ))}
          <p className="text-muted-foreground">
            These files are not active yet. Review the generated source,
            configure credentials in the secret store, and reload the repository
            before materializing.
          </p>
          <ol className="list-decimal space-y-1 pl-5">
            {result.next_steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </div>
      ) : review ? (
        <div className="space-y-4 text-sm">
          <h3 className="font-medium">Review project changes</h3>
          <dl className="grid grid-cols-[140px_1fr] gap-2">
            <dt>Package</dt>
            <dd>{kind.package}</dd>
            {kind.fields.map((field) => (
              <React.Fragment key={field.name}>
                <dt>{field.label}</dt>
                <dd className="break-all">
                  {shownValue(field, review.values[field.name])}
                </dd>
              </React.Fragment>
            ))}
          </dl>
          <p className="text-muted-foreground">
            The API writes the files the package generates. Existing targets are
            rejected. No data is loaded by this action.
          </p>
          <div className="flex gap-2">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setReview(null)}
            >
              Edit
            </Button>
            <Button disabled={busy} onClick={() => void create()}>
              {busy ? 'Creating files…' : 'Create workflow files'}
            </Button>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault()
            const form = new FormData(event.currentTarget)
            const parsed = sourceWorkflowInputSchema.safeParse({
              contribution_id: kind.id,
              provider: kind.provider,
              values: Object.fromEntries(
                kind.fields.map((field) => [
                  field.name,
                  fieldValue(field, form),
                ]),
              ),
            })
            if (parsed.success) {
              setError('')
              setReview(parsed.data)
            } else
              setError(
                parsed.error.issues
                  .map(
                    (issue) =>
                      `${issue.path.slice(-1).join('.')}: ${issue.message}`,
                  )
                  .join(' '),
              )
          }}
        >
          {kind.fields.map((field) => (
            <label key={field.name} className="flex flex-col gap-1.5 text-sm">
              <span>
                {field.label}
                {field.required ? '' : ' (optional)'}
              </span>
              <FieldControl field={field} />
              {field.description ? (
                <span
                  id={`${field.name}-help`}
                  className="text-xs text-muted-foreground"
                >
                  {field.description}
                </span>
              ) : null}
            </label>
          ))}
          <div className="flex items-end">
            <Button type="submit">Review workflow files</Button>
          </div>
        </form>
      )}
      {error ? (
        <p role="alert" className="mt-3 text-sm text-bad-text">
          {error}
        </p>
      ) : null}
    </section>
  )
}

/** Renders an installed source kind's declared fields and writes reviewed project files. */
import * as React from 'react'
import {
  createSourceWorkflow,
  sourceWorkflowInputSchema,
} from '@/lib/data/api/sources'
import { CommandsIn } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import { Input, Textarea } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Facts } from '@/components/ui/facts'
import { Block } from '@/components/ui/split'
import { Checkbox } from '@/components/ui/checkbox'
import { Select } from '@/components/ui/select'
import { Labelled } from '@/components/ui/field'
import type {
  SourceKind,
  SourceKindField,
  SourceWorkflowInput,
} from '@/lib/data/api/sources'

type FieldValue = string | boolean | Array<string>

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
      <Checkbox
        {...common}
        required={false}
        defaultChecked={field.default === true}
      />
    )
  if (field.field_type === 'select')
    return (
      <Select
        {...common}
        defaultValue={defaultText(field) ?? field.options[0]}
        options={field.options.map((option) => ({
          value: option,
          label: option,
        }))}
      />
    )
  if (field.field_type === 'textarea')
    return <Textarea {...common} rows={3} defaultValue={defaultText(field)} />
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

export function SourceKindForm({ kind }: { kind: SourceKind }) {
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
          : 'phlo could not write the files. Look at the project before you try again.',
      )
    } finally {
      setBusy(false)
    }
  }
  const title = result
    ? 'The files are written'
    : review
      ? 'Check it before phlo writes the files'
      : 'What to load'
  return (
    <Block title={title}>
      {result ? (
        <div className="flex flex-col gap-2 text-[13px]">
          <ul className="list-disc space-y-1 pl-5">
            {result.files.map((file) => (
              <li key={file} className="font-mono text-xs break-all">
                {file}
              </li>
            ))}
          </ul>
          {result.validations.length ? null : (
            <p>
              phlo could not check them: {kind.package} does not say which files
              to check.
            </p>
          )}
          {result.validations.map((item) => (
            <p key={item.file}>
              {item.valid ? 'Checked, and right' : 'Checked, and not right'}:{' '}
              <code>{item.file}</code>
              {item.errors.length ? `. ${item.errors.join('; ')}` : ''}
              {item.warnings.length
                ? `. Have a look at: ${item.warnings.join('; ')}`
                : ''}
            </p>
          ))}
          <p className="text-muted-foreground">
            Nothing is loaded yet. Read the files, put any passwords in the
            project’s secrets, and restart the services. The table is then in
            Tables, ready to load.
          </p>
          <ol className="list-decimal space-y-1 pl-5">
            {result.next_steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <CommandsIn text={result.next_steps.join('\n')} />
        </div>
      ) : review ? (
        <div className="flex flex-col gap-3 text-[13px]">
          <Facts
            keyWidth={140}
            items={[
              ['Package', kind.package],
              ...kind.fields.map(
                (field) =>
                  [
                    field.label,
                    shownValue(field, review.values[field.name]),
                  ] as const,
              ),
            ]}
          />
          <p className="text-muted-foreground">
            phlo writes new files in the project and never replaces a file that
            is there. It does not load anything yet.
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
              {busy ? 'Writing the files…' : 'Write the files'}
            </Button>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-3 @min-[40rem]/page:grid-cols-2"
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
            <Labelled
              key={field.name}
              label={
                <>
                  {field.label}
                  {field.required ? '' : ' (optional)'}
                </>
              }
            >
              <FieldControl field={field} />
              {field.description ? (
                <span
                  id={`${field.name}-help`}
                  className="text-xs text-muted-foreground"
                >
                  {field.description}
                </span>
              ) : null}
            </Labelled>
          ))}
          <div className="flex items-end">
            <Button type="submit">Continue</Button>
          </div>
        </form>
      )}
      {error ? (
        <Said tone="bad" className="mt-3">
          {error}
        </Said>
      ) : null}
    </Block>
  )
}

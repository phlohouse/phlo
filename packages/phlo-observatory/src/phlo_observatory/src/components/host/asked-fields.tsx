/** What a person fills in for something that says itself what it needs. */
import * as React from 'react'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import type { FieldValues } from '@/lib/asked-fields'
import type { AskedField } from '@/lib/data/api/host'

export function AskedFields({
  fields,
  values,
  onType,
}: {
  fields: Array<AskedField>
  values: FieldValues
  onType: (name: string, value: string) => void
}) {
  return (
    <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
      {fields.map((field) => (
        <OneField
          key={field.name}
          field={field}
          // Short ones stand beside each other.
          wide={['link', 'emails'].includes(field.kind) || fields.length === 1}
          value={values[field.name]}
          onChange={(value) => onType(field.name, value)}
        />
      ))}
    </div>
  )
}

const inputs: Record<AskedField['kind'], React.ComponentProps<typeof Input>> = {
  text: { autoComplete: 'off' },
  link: { type: 'url', autoComplete: 'off' },
  emails: { type: 'email', multiple: true, autoComplete: 'email' },
  port: { inputMode: 'numeric' },
  password: { type: 'password', autoComplete: 'new-password' },
}

function OneField({
  field,
  wide,
  value,
  onChange,
}: {
  field: AskedField
  wide: boolean
  value: string
  onChange: (value: string) => void
}) {
  const { label, kind, required, placeholder, help, help_url: page } = field
  return (
    <Field className={wide ? '@min-[40rem]/page:col-span-2' : undefined}>
      <FieldLabel optional={!required}>{label}</FieldLabel>
      <Input
        {...inputs[kind]}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      {help || page ? (
        <FieldDescription>
          {help}{' '}
          {page ? (
            <a href={page} target="_blank" rel="noreferrer">
              How to get it
            </a>
          ) : null}
        </FieldDescription>
      ) : null}
    </Field>
  )
}

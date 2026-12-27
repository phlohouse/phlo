/** Choosing where the files of the tables are: in a bucket, or in the project. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { isFilledIn, movingFiles } from '@/lib/storage'
import type { FilesForm, FilesPlace } from '@/lib/storage'
import type { Storage } from '@/lib/data/api/storage'
import type { Env } from '@/lib/data/types'

const nothing: FilesForm = {
  address: '',
  region: '',
  endpoint: '',
  folder: '',
  access: '',
  secret: '',
}

const buckets: Array<{ value: FilesPlace; label: string }> = [
  { value: 'r2', label: 'A Cloudflare R2 bucket' },
  { value: 's3', label: 'An Amazon S3 bucket' },
  { value: 'other', label: 'A bucket at another S3 service' },
]
const back = { value: 'here' as const, label: 'In the project' }

export function FilesMoveDialog({
  env,
  home,
  helperRuns,
  onClose,
}: {
  env: Env
  home: NonNullable<Storage['home']>
  helperRuns: boolean
  onClose: () => void
}) {
  const [to, setTo] = React.useState<FilesPlace>('r2')
  const [form, setForm] = React.useState(nothing)
  // The page shows the new place once this is done, and the old one is meant here.
  const [from] = React.useState(home)
  const typed = Object.fromEntries(
    Object.entries(form).map(([name, value]) => [name, value.trim()]),
  ) as FilesForm
  const text = (name: keyof FilesForm) => ({
    autoComplete: 'off',
    value: form[name],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [name]: event.target.value }),
  })
  return (
    <HostChangeDialog
      env={env}
      change={movingFiles(to, typed, from.place)}
      helperRuns={helperRuns}
      ready={isFilledIn(to, typed)}
      onClose={onClose}
      onDone={() => undefined}
    >
      <div className="flex flex-col gap-3">
        <Field>
          <FieldLabel>Keep them in</FieldLabel>
          <Select
            aria-label="Keep them in"
            value={to}
            onValueChange={(value) => {
              setTo(value)
              setForm({ ...form, address: '' })
            }}
            options={from.in_project ? buckets : [back, ...buckets]}
          />
        </Field>
        {to === 'here' ? null : <BucketFields to={to} text={text} />}
      </div>
    </HostChangeDialog>
  )
}

function BucketFields({
  to,
  text,
}: {
  to: Exclude<FilesPlace, 'here'>
  text: (name: keyof FilesForm) => React.ComponentProps<typeof Input>
}) {
  return (
    <>
      {to === 'r2' ? (
        <Field>
          <FieldLabel>Address of the bucket</FieldLabel>
          <Input
            placeholder="https://ACCOUNT_ID.r2.cloudflarestorage.com/lake"
            {...text('address')}
          />
          <FieldDescription>
            Make a bucket{' '}
            <a
              href="https://dash.cloudflare.com/?to=/:account/r2/overview"
              target="_blank"
              rel="noreferrer"
            >
              in Cloudflare
            </a>
            . Its settings show this address as “S3 API”. Then make a key under
            “Manage API tokens”, with “Object Read &amp; Write” for that bucket.
          </FieldDescription>
        </Field>
      ) : (
        <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
          <Field>
            <FieldLabel>Bucket</FieldLabel>
            <Input placeholder="s3://my-lake" {...text('address')} />
          </Field>
          <Field>
            <FieldLabel>Region</FieldLabel>
            <Input placeholder="eu-west-2" {...text('region')} />
          </Field>
        </div>
      )}
      {to === 'other' ? (
        <Field>
          <FieldLabel>Address of the service</FieldLabel>
          <Input
            placeholder="https://storage.example.com"
            {...text('endpoint')}
          />
        </Field>
      ) : null}
      <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
        <Field>
          <FieldLabel>Access key</FieldLabel>
          <Input {...text('access')} />
        </Field>
        <Field>
          <FieldLabel>Secret key</FieldLabel>
          <Input
            {...text('secret')}
            type="password"
            autoComplete="new-password"
          />
        </Field>
      </div>
      <Field>
        <FieldLabel optional>Folder in the bucket</FieldLabel>
        <Input placeholder="The project’s name" {...text('folder')} />
      </Field>
    </>
  )
}

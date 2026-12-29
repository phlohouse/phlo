/** Keeping the lakehouse's catalogue in MotherDuck, and bringing it back. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { CheckLine } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Notice } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import {
  canTryMotherDuck,
  leavingMotherDuck,
  usingMotherDuck,
} from '@/lib/storage'
import type { MotherDuckForm } from '@/lib/storage'
import type { Env } from '@/lib/data/types'

export function MotherDuckDialog({
  env,
  there: now,
  inBucket,
  helperRuns,
  onClose,
}: {
  env: Env
  /** The database that has the catalogue, if MotherDuck does. */
  there: string | null
  inBucket: boolean
  helperRuns: boolean
  onClose: () => void
}) {
  // The page shows the new place once this is done, and the old one is meant here.
  const [there] = React.useState(now)
  const [back, setBack] = React.useState(there !== null)
  const [form, setForm] = React.useState<MotherDuckForm>({
    database: '',
    token: '',
    shareKeys: true,
  })
  const typed = {
    ...form,
    database: form.database.trim(),
    token: form.token.trim(),
  }
  const leaving = there !== null && back
  return (
    <HostChangeDialog
      env={env}
      change={
        leaving ? leavingMotherDuck(there) : usingMotherDuck(typed, there)
      }
      helperRuns={helperRuns}
      ready={leaving || (inBucket && canTryMotherDuck(typed))}
      onClose={onClose}
      onDone={() => undefined}
    >
      <div className="flex flex-col gap-3">
        {there === null ? null : (
          <Field>
            <FieldLabel>What to do</FieldLabel>
            <Select
              aria-label="What to do"
              value={back ? 'back' : 'token'}
              onValueChange={(value) => setBack(value === 'back')}
              options={[
                { value: 'back', label: 'Bring the catalogue back' },
                { value: 'token', label: 'Give phlo a new token' },
              ]}
            />
          </Field>
        )}
        {inBucket ? null : (
          <Notice tone="warn">
            The files of the tables are in the project, where MotherDuck cannot
            reach them. Move them to a bucket first, with “Move the files”.
          </Notice>
        )}
        {leaving || !inBucket ? null : (
          <Fields form={form} setForm={setForm} there={there} />
        )}
      </div>
    </HostChangeDialog>
  )
}

function Fields({
  form,
  setForm,
  there,
}: {
  form: MotherDuckForm
  setForm: (form: MotherDuckForm) => void
  there: string | null
}) {
  return (
    <>
      <Field>
        <FieldLabel>Access token</FieldLabel>
        <Input
          type="password"
          autoComplete="new-password"
          value={form.token}
          onChange={(event) => setForm({ ...form, token: event.target.value })}
        />
        <FieldDescription>
          Make one with read and write access{' '}
          <a
            href="https://app.motherduck.com/settings/tokens"
            target="_blank"
            rel="noreferrer"
          >
            in MotherDuck
          </a>
          .
        </FieldDescription>
      </Field>
      {there === null ? (
        <Field>
          <FieldLabel optional>Name of the database there</FieldLabel>
          <Input
            placeholder="The project’s name"
            autoComplete="off"
            value={form.database}
            onChange={(event) =>
              setForm({ ...form, database: event.target.value })
            }
          />
          <FieldDescription>
            Small letters, digits and _, starting with a letter.
          </FieldDescription>
        </Field>
      ) : null}
      <CheckLine
        checked={form.shareKeys}
        onCheckedChange={(checked) => setForm({ ...form, shareKeys: checked })}
      >
        Give MotherDuck the keys of the bucket, so that the tables open there
        too
      </CheckLine>
    </>
  )
}

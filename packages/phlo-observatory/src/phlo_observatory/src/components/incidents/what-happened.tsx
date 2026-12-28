/** What happened in an incident and who looks after it, and the way to say so. */
import * as React from 'react'
import { incidentOperationKey, updateIncident } from '@/lib/data/api/incidents'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { NamedOwner } from '@/components/assets/table-owner'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import type { IncidentRecord } from '@/lib/data/api/incidents'
import type { Env } from '@/lib/data/types'

type Props = { env: Env; incident: IncidentRecord }

async function change(
  env: Env,
  { id, version }: Pick<IncidentRecord, 'id' | 'version'>,
  update: { description: string } | { owner: string | null },
) {
  await updateIncident({
    data: {
      env,
      id,
      version,
      idempotency_key: incidentOperationKey(
        env,
        id,
        Object.keys(update).join(),
        `${version}:${Object.values(update).join()}`,
      ),
      update,
    },
  })
  return null
}

export const IncidentOwner = ({ env, incident }: Props) => (
  <NamedOwner
    env={env}
    about={incident.title}
    name={incident.title}
    title="Who looks after this incident?"
    owner={incident.owner}
    canName
    save={(name) => change(env, incident, { owner: name || null })}
  />
)

export function WhatHappened({ env, incident }: Props) {
  const [open, setOpen] = React.useState(false)
  if (incident.description) return <>{incident.description}</>
  return (
    <>
      Nobody has written what happened yet.{' '}
      <Button
        variant="link"
        className="text-[length:inherit]"
        onClick={() => setOpen(true)}
      >
        Write it
      </Button>
      <SayDialog open={open} onClose={() => setOpen(false)}>
        <HappenedForm
          env={env}
          incident={incident}
          onClose={() => setOpen(false)}
        />
      </SayDialog>
    </>
  )
}

function HappenedForm({
  env,
  incident: { id, title, version },
  onClose,
}: Props & { onClose: () => void }) {
  const [text, setText] = React.useState('')
  const description = text.trim()
  const save = () => change(env, { id, version }, { description })
  return (
    <SayForm
      title="What happened?"
      about={title}
      ready={Boolean(description)}
      save={save}
      onClose={onClose}
    >
      <Field>
        <FieldLabel>What happened</FieldLabel>
        <Textarea
          rows={4}
          maxLength={10_000}
          value={text}
          placeholder="What went wrong, and what it affects"
          onChange={(event) => setText(event.target.value)}
        />
      </Field>
    </SayForm>
  )
}

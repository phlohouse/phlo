/** What someone can do about passwords and keys: swap them, bring their own, encrypt them. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { nameProblem, whatSwappingDoes, whoReads } from '@/lib/secrets'
import { counted } from '@/lib/words'
import type { HostChange } from '@/components/host/change-dialog'
import type { Secret, Secrets } from '@/lib/data/api/secrets'
import type { Env } from '@/lib/data/types'

export type SecretAsk =
  | { what: 'swap'; secrets: Array<Secret> }
  | { what: 'swap-back' }
  | { what: 'encrypt' }
  | { what: 'add' }
  | { what: 'fill'; secret: Secret }
  | { what: 'remove'; secret: Secret }

type Common = {
  env: Env
  found: Secrets
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}

const restored =
  'A service that does not start with it gets back what it had before.'

export function SecretDialog({
  ask,
  found,
  ...common
}: Common & { ask: SecretAsk }) {
  switch (ask.what) {
    case 'add':
      return <Add found={found} {...common} />
    case 'fill':
      return <Fill secret={ask.secret} {...common} />
    default:
      return <HostChangeDialog change={plain(ask, found)} {...common} />
  }
}

function plain(
  ask: Exclude<SecretAsk, { what: 'add' | 'fill' }>,
  found: Secrets,
): HostChange {
  switch (ask.what) {
    case 'swap': {
      const names = ask.secrets.map(({ name }) => name)
      const one = names.length === 1
      return {
        kind: 'secrets.swap',
        details: { names },
        title: one
          ? `Swap ${names[0]}`
          : `Swap ${counted(names.length, 'password')} for new ones`,
        changes: whatSwappingDoes(ask.secrets),
        stays: [
          'Your tables, and everything in them.',
          'The keys you brought yourself.',
        ],
        command: `phlo secrets rotate ${names.join(' ')}`,
        action: one ? 'Swap it' : 'Swap them',
        doing: one ? 'Swapping it' : 'Swapping them',
        done: one
          ? 'It has a new value, and everything works with it.'
          : 'They have new values, and everything works with them.',
      }
    }
    case 'swap-back':
      return {
        kind: 'secrets.swap.undo',
        details: {},
        title: 'Put the old values back',
        changes: [
          `${counted(found.unfinished.length, 'password')} get back the value from before the swap that was cut off.`,
          'The services that read them restart.',
        ],
        stays: ['Your tables, and everything in them.'],
        command: 'phlo secrets rotate --rollback',
        action: 'Put them back',
        doing: 'Putting them back',
        done: 'The old values are back.',
      }
    case 'encrypt':
      return {
        kind: 'secrets.encrypt',
        details: {},
        title: 'Encrypt the passwords',
        changes: [
          'They move into .phlo/secrets.sops.env, encrypted. The file that anyone could read is deleted.',
          `The key that opens it is in ${found.kept.key_file}, on the lakehouse’s computer. phlo makes one if there is none.`,
          'Copy that key somewhere safe. Without it, nobody can start this lakehouse or go back to a backup.',
        ],
        stays: ['Every password keeps its value, and nothing restarts.'],
        command: 'phlo secrets encrypt',
        action: 'Encrypt them',
        doing: 'Encrypting them',
        done: `They are encrypted. Now copy the key in ${found.kept.key_file} somewhere safe.`,
      }
    default: {
      const { name } = ask.secret
      return {
        kind: 'secrets.remove',
        details: { name },
        title: `Remove ${name}`,
        changes: [
          'Its value is deleted, and phlo cannot bring it back.',
          `What reads it restarts without it: ${whoReads(ask.secret)}.`,
          restored,
        ],
        stays: [
          'The key itself still works where you got it. Cancel it there too.',
        ],
        command: `phlo secrets unset ${name} --apply`,
        action: 'Remove it',
        doing: 'Removing it',
        done: 'It is gone.',
      }
    }
  }
}

const saving = (name: string) => ({
  kind: 'secrets.set',
  changes: [
    'phlo keeps it with the other passwords. No page shows it again.',
    'The services that read it, and those that run your code, restart. These pages can go away for a moment.',
    restored,
  ],
  stays: ['Your tables, and every other password.'],
  command: `phlo secrets set ${name || 'NAME'} --apply`,
  doing: 'Saving it',
  done: 'It is saved, and everything that reads it has it.',
})

function Value({
  value,
  onChange,
}: {
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Field>
      <FieldLabel>Its value</FieldLabel>
      <Input
        type="password"
        autoComplete="new-password"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <FieldDescription>Paste it here. It has to be one line.</FieldDescription>
    </Field>
  )
}

function Fill({
  secret,
  ...common
}: Omit<Common, 'found'> & { secret: Secret }) {
  const [value, setValue] = React.useState('')
  const { name, has_value: had } = secret
  return (
    <HostChangeDialog
      change={{
        ...saving(name),
        details: { name, value },
        title: had ? `Change ${name}` : `Fill in ${name}`,
        action: 'Save it',
      }}
      ready={value !== ''}
      {...common}
    >
      <Value value={value} onChange={setValue} />
    </HostChangeDialog>
  )
}

function Add({ found, ...common }: Common) {
  const [name, setName] = React.useState('')
  const [value, setValue] = React.useState('')
  const problem = nameProblem(name, found.secrets)
  return (
    <HostChangeDialog
      change={{
        ...saving(name),
        details: { name, value },
        title: 'Add a key',
        action: 'Add it',
      }}
      ready={name !== '' && value !== '' && !problem}
      {...common}
    >
      <div className="flex flex-col gap-3">
        <Field>
          <FieldLabel>Its name</FieldLabel>
          <Input
            autoComplete="off"
            placeholder="GITHUB_TOKEN"
            value={name}
            onChange={(event) =>
              setName(event.target.value.toUpperCase().trim())
            }
          />
          <FieldDescription>
            Your pipelines read it as an environment variable with this name.
          </FieldDescription>
          {problem ? <Said tone="bad">{problem}</Said> : null}
        </Field>
        <Value value={value} onChange={setValue} />
      </div>
    </HostChangeDialog>
  )
}

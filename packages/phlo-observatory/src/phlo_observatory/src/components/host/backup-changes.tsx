/** What someone can do about backups: make one, go back to one, plan them, send them away. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { CheckLine } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { becomes, cronFor, dailyAt, isTable, nameBeside } from '@/lib/backups'
import { getActivityRuns } from '@/lib/data/api/activity'
import { dayAndClock } from '@/lib/time'
import { counted, memory } from '@/lib/words'
import type { HostChange } from '@/components/host/change-dialog'
import type { Backup, Backups } from '@/lib/data/api/backups'
import type { Env } from '@/lib/data/types'

export type BackupAsk =
  | { what: 'create' | 'plan' | 'unplan' | 'send' | 'unsend' }
  | { what: 'check' | 'restore' | 'table'; backup: Backup }

type Common = {
  env: Env
  found: Backups
  zone: string
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}

/** The dialog for what was asked. Its key starts it anew for each. */
export function BackupDialog({ ask, ...common }: Common & { ask: BackupAsk }) {
  switch (ask.what) {
    case 'restore':
      return <Restore backup={ask.backup} {...common} />
    case 'table':
      return <OneTable backup={ask.backup} {...common} />
    case 'plan':
      return <PlanBackups {...common} />
    case 'send':
      return <SendAway {...common} />
    default:
      return <Plain change={plain(ask, common)} {...common} />
  }
}

function Plain({
  change,
  found: _found,
  zone: _zone,
  ...common
}: Common & { change: HostChange }) {
  return <HostChangeDialog change={change} {...common} />
}

function plain(ask: BackupAsk, { found, zone }: Common): HostChange {
  switch (ask.what) {
    case 'check':
      return {
        kind: 'backups.check',
        details: { backup: ask.backup.backup_id },
        title: `Check the backup of ${taken(ask.backup, zone)}`,
        changes: [
          'Nothing. phlo reads every file of the backup and compares it with what it wrote then.',
        ],
        stays: ['The backup, and your lakehouse.'],
        command: `phlo backup verify ${ask.backup.backup_id}`,
        action: 'Check it',
        doing: 'Reading it',
        done: 'It is whole. You can go back to it.',
      }
    case 'unplan':
      return {
        kind: 'backups.schedule.off',
        details: {},
        title: 'Stop backing up by itself',
        changes: ['Backups are only made when someone asks for one.'],
        stays: ['The backups you have. None of them are deleted.'],
        command: 'phlo backup schedule disable',
        action: 'Stop it',
        doing: 'Stopping it',
        done: 'No more backups are made by themselves.',
      }
    case 'unsend':
      return {
        kind: 'backups.remote.off',
        details: {},
        title: 'Keep backups on this computer only',
        changes: [
          'New backups are not sent to the bucket. phlo forgets its keys.',
        ],
        stays: ['The backups that are in the bucket.'],
        command: 'phlo backup remote off',
        action: 'Stop sending them',
        doing: 'Changing it',
        done: 'New backups stay on this computer.',
      }
    default:
      return create(found)
  }
}

const pause = (
  { online, waits_for_runs }: Pick<Backups, 'online' | 'waits_for_runs'>,
  when: string,
) =>
  waits_for_runs
    ? `The services stop while the data is copied, and then start again. The backup waits up to half an hour for a run that is going on ${when}.`
    : online
      ? 'These pages stop for a few seconds. The other services keep on.'
      : `The services stop while the data is copied, and then start again. A run that is going on ${when} is cut off.`

function create(found: Backups): HostChange {
  const size = found.backups.find((backup) => backup.size_bytes)?.size_bytes
  return {
    kind: 'backups.create',
    details: {},
    title: 'Back up the lakehouse now',
    changes: [
      `Tables, run history, passwords, settings and who may do what are copied, all from the same moment.${
        size
          ? ` The last backup took ${memory(size, null)}, and ${memory(found.free_bytes, null)} is free.`
          : ''
      }`,
      pause(found, 'now'),
      ...(found.remote
        ? [`A copy goes to the bucket ${found.remote.bucket}.`]
        : []),
    ],
    stays: ['Your data, and the backups you have.'],
    command: 'phlo backup create',
    action: 'Back up now',
    doing: 'Backing up',
    done: 'The backup is made. It was read back, and it is whole.',
  }
}

const taken = (backup: Backup, zone: string) =>
  backup.created_at ? dayAndClock(backup.created_at, zone) : backup.backup_id

/** How many runs there were since then, when these pages can tell. */
function useRunsSince(env: Env, at: string | null | undefined) {
  const [runs, setRuns] = React.useState<number | null>(null)
  React.useEffect(() => {
    if (!at) return
    let gone = false
    void getActivityRuns({
      data: { env, range: '30d', start: at, end: new Date().toISOString() },
    }).then(
      (found) => {
        if (!gone) setRuns(found.total)
      },
      () => undefined,
    )
    return () => {
      gone = true
    }
  }, [env, at])
  return runs
}

function Restore({
  backup,
  env,
  found: _found,
  zone,
  ...common
}: Common & { backup: Backup }) {
  const [keep, setKeep] = React.useState(true)
  const runs = useRunsSince(env, backup.created_at)
  const when = taken(backup, zone)
  const id = backup.backup_id
  const lost = runs
    ? `You lose what came after ${when}: what ${counted(runs, 'run')} loaded, and every change people made since.`
    : `You lose what came after ${when}: what was loaded, and every change people made since.`
  return (
    <HostChangeDialog
      env={env}
      change={{
        kind: 'backups.restore',
        details: { backup: id, keep_current: keep },
        title: `Go back to ${when}`,
        changes: [
          ...becomes(backup),
          lost,
          'Everything stops while this goes on, these pages too. They come back when it is done.',
        ],
        stays: [
          'Models and pipelines. Those go back with git.',
          'The backups you have.',
        ],
        command: `phlo restore ${id} --confirm ${id}${keep ? ' --keep-current' : ''}`,
        action: `Go back to ${when}`,
        doing: 'Going back',
        done: `The lakehouse is as it was on ${when}. It was compared with the backup, and it is the same.`,
      }}
      {...common}
    >
      <CheckLine checked={keep} onCheckedChange={setKeep}>
        Back up what is there now first, so that I can change my mind
      </CheckLine>
    </HostChangeDialog>
  )
}

type TableAsk = {
  backup: Backup
  when: string
  /** The table, or what to call it while nobody chose one. */
  table: string
  found: Pick<Backups, 'online' | 'waits_for_runs'>
}

function replacing(
  { backup: { backup_id: id }, when, table, found }: TableAsk,
  keep: boolean,
): HostChange {
  return {
    kind: 'backups.table',
    details: { backup: id, table, as_name: null, keep_current: keep },
    title: `Get one table from ${when}`,
    changes: [
      `${table} gets the rows and columns it had then. What was loaded into it since is gone, and those loads still count as done.`,
      ...(keep ? [pause(found, 'now')] : []),
    ],
    stays: [
      'Every other table, and run history, passwords and settings.',
      ...(keep ? [] : ['The services keep running.']),
    ],
    command: `phlo restore ${id} --table ${table} --confirm ${id}${keep ? ' --keep-current' : ''}`,
    action: 'Replace it',
    doing: 'Opening the backup and copying the table',
    done: `${table} is as it was on ${when}. It was compared with the backup, and it is the same.`,
  }
}

function besides(
  { backup: { backup_id: id }, when, table }: TableAsk,
  name: string,
): HostChange {
  return {
    kind: 'backups.table',
    details: { backup: id, table, as_name: name, keep_current: false },
    title: `Get one table from ${when}`,
    changes: [
      `A new table ${name} gets the rows and columns that ${table} had then.`,
    ],
    stays: [
      `${table} as it is now, and everything else.`,
      'The services keep running.',
    ],
    command: `phlo restore ${id} --table ${table} --as ${name} --confirm ${id}`,
    action: 'Make the new table',
    doing: 'Opening the backup and copying the table',
    done: `${name} is what ${table} was on ${when}. It was compared with the backup, and it is the same.`,
  }
}

const instead = 'instead'
const beside = 'beside'

function OneTable({
  backup,
  found,
  zone,
  ...common
}: Common & { backup: Backup }) {
  const [table, setTable] = React.useState(backup.tables?.at(0) ?? '')
  const [how, setHow] = React.useState(instead)
  const [typed, setTyped] = React.useState<string | null>(null)
  const [keep, setKeep] = React.useState(true)
  const name = table.trim()
  const other = (typed ?? nameBeside(name)).trim()
  const asked = {
    backup,
    when: taken(backup, zone),
    table: name || 'NAME',
    found,
  }
  const replaces = how === instead
  return (
    <HostChangeDialog
      change={
        replaces ? replacing(asked, keep) : besides(asked, other || 'NAME')
      }
      ready={isTable(name) && (replaces || isTable(other))}
      {...common}
    >
      <div className="flex flex-col gap-3">
        <WhichTable backup={backup} table={table} onTable={setTable} />
        <Field>
          <FieldLabel>What to do with it</FieldLabel>
          <Select
            aria-label="What to do with it"
            value={how}
            onValueChange={setHow}
            options={[
              { value: instead, label: 'Replace the one there now' },
              { value: beside, label: 'Put it beside the one there now' },
            ]}
          />
        </Field>
        {replaces ? (
          <CheckLine checked={keep} onCheckedChange={setKeep}>
            Back up what is there now first, so that I can change my mind
          </CheckLine>
        ) : (
          <Field>
            <FieldLabel>Name of the new table</FieldLabel>
            <Input
              autoComplete="off"
              value={typed ?? nameBeside(name)}
              onChange={(event) => setTyped(event.target.value)}
            />
          </Field>
        )}
      </div>
    </HostChangeDialog>
  )
}

function WhichTable({
  backup: { backup_id: id, tables },
  table,
  onTable,
}: {
  backup: Backup
  table: string
  onTable: (table: string) => void
}) {
  return (
    <Field>
      <FieldLabel>Table</FieldLabel>
      {tables ? (
        <Select
          aria-label="Table"
          value={table}
          onValueChange={onTable}
          options={tables.map((value) => ({ value, label: value }))}
        />
      ) : (
        <>
          <Input
            autoComplete="off"
            placeholder="raw.orders"
            value={table}
            onChange={(event) => onTable(event.target.value)}
          />
          <FieldDescription>
            This backup has no list of its tables. A terminal can look: phlo
            backup tables {id}
          </FieldDescription>
        </>
      )}
    </Field>
  )
}

const ages = [7, 14, 30, 90, 365]

function PlanBackups({ found, zone: _zone, ...common }: Common) {
  const now = found.schedule.schedule
  const [at, setAt] = React.useState(dailyAt(now) ?? '02:00')
  const [days, setDays] = React.useState(String(found.keep_days ?? 14))
  const cron = cronFor(at)
  const options = [...new Set([...ages, Number(days)])].sort((a, b) => a - b)
  return (
    <HostChangeDialog
      change={{
        kind: 'backups.schedule.on',
        details: { cron: cron ?? '', keep_days: Number(days) },
        title: 'Back up every day',
        changes: [
          pause(found, 'then'),
          `The backups of the last ${days} days are kept. Older ones are deleted, but never the newest, or one that an upgrade can go back to.`,
          ...(now && !dailyAt(now)
            ? [`This takes the place of the schedule there is now: ${now}.`]
            : []),
        ],
        stays: ['Your data.'],
        command: `phlo backup schedule enable --cron "${cron ?? '0 2 * * *'}" --keep-days ${days}`,
        action: 'Back up every day',
        doing: 'Setting it up',
        done: `A backup is made every day at ${at}. The computer has to be on then.`,
      }}
      ready={cron !== null}
      {...common}
    >
      <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
        <Field>
          <FieldLabel>Every day at</FieldLabel>
          <Input
            type="time"
            value={at}
            onChange={(event) => setAt(event.target.value)}
          />
          <FieldDescription>
            By the clock of the lakehouse’s computer.
          </FieldDescription>
        </Field>
        <Field>
          <FieldLabel>Keep each for</FieldLabel>
          <Select
            aria-label="Keep each for"
            value={days}
            onValueChange={setDays}
            options={options.map((value) => ({
              value: String(value),
              label: value === 365 ? 'A year' : counted(value, 'day'),
            }))}
          />
        </Field>
      </div>
    </HostChangeDialog>
  )
}

const noBucket = {
  endpoint: '',
  bucket: '',
  region: '',
  access: '',
  secret: '',
  lock: '30',
}

const unlocked = 'no'
const locks = [
  { value: unlocked, label: 'Do not lock them' },
  { value: '30', label: 'For 30 days' },
  { value: '90', label: 'For 90 days' },
  { value: '365', label: 'For a year' },
]

const spaces = /\s/

function SendAway({ found: _found, zone: _zone, ...common }: Common) {
  const [form, setForm] = React.useState(noBucket)
  const text = (name: Exclude<keyof typeof noBucket, 'lock'>) => ({
    value: form[name],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [name]: event.target.value }),
  })
  const { endpoint, bucket, region, access, secret, lock } = Object.fromEntries(
    Object.entries(form).map(([name, value]) => [name, value.trim()]),
  ) as typeof form
  const typed = [endpoint, bucket, access, secret]
  return (
    <HostChangeDialog
      change={{
        kind: 'backups.remote.on',
        details: {
          endpoint,
          bucket,
          region: region || null,
          lock_days: lock === unlocked ? null : Number(lock),
          access_key: access,
          secret_key: secret,
        },
        title: 'Send a copy of every backup away',
        changes: [
          'phlo writes to the bucket first. If that does not work, nothing changes.',
          'Every new backup goes there too. The ones you have stay only here.',
          'phlo keeps the keys with the project’s passwords. No service gets them.',
        ],
        stays: ['Backups on this computer are made as before.'],
        command: [
          'phlo backup remote on',
          `--endpoint ${endpoint || 'ADDRESS'}`,
          `--bucket ${bucket || 'NAME'}`,
          ...(region ? [`--region ${region}`] : []),
          ...(lock === unlocked ? [] : [`--lock-days ${lock}`]),
        ].join(' '),
        action: 'Try it and turn it on',
        doing: 'Trying the bucket',
        done: 'It works. The next backup goes there too.',
      }}
      ready={typed.every((value) => value && !spaces.test(value))}
      {...common}
    >
      <div className="flex flex-col gap-3">
        <Field>
          <FieldLabel>Address of the storage</FieldLabel>
          <Input
            autoComplete="off"
            placeholder="https://s3.eu-west-1.amazonaws.com"
            {...text('endpoint')}
          />
          <FieldDescription>
            Amazon S3, or anything that works the same way. Not storage on this
            computer: the copies are for the day it breaks.
          </FieldDescription>
        </Field>
        <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
          <Field>
            <FieldLabel>Bucket</FieldLabel>
            <Input autoComplete="off" {...text('bucket')} />
          </Field>
          <Field>
            <FieldLabel optional>Region</FieldLabel>
            <Input
              autoComplete="off"
              placeholder="eu-west-1"
              {...text('region')}
            />
          </Field>
          <Field>
            <FieldLabel>Access key</FieldLabel>
            <Input autoComplete="off" {...text('access')} />
          </Field>
          <Field>
            <FieldLabel>Secret key</FieldLabel>
            <Input
              type="password"
              autoComplete="new-password"
              {...text('secret')}
            />
          </Field>
        </div>
        <Field>
          <FieldLabel>Lock each copy</FieldLabel>
          <Select
            aria-label="Lock each copy"
            value={lock}
            onValueChange={(value) => setForm({ ...form, lock: value })}
            options={locks}
          />
          <FieldDescription>
            {lock === unlocked
              ? 'Anyone who has the keys can delete a copy.'
              : 'A locked copy cannot be deleted by accident until then. The bucket needs a lock from the start: name a new one, and phlo makes it.'}
          </FieldDescription>
        </Field>
      </div>
    </HostChangeDialog>
  )
}

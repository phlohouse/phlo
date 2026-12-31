/** Asks what phlo does about problems by itself: looking into them, and making issues. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import {
  WhereFields,
  useTrackers,
  useWhere,
} from '@/components/problems/issues'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { whole } from '@/lib/upkeep'
import type { UpkeepWatch } from '@/lib/data/api/upkeep'
import type { Env } from '@/lib/data/types'

type Props = {
  env: Env
  watch: UpkeepWatch
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}

const stays = {
  'look-into': [
    'The project and its data. What Flo offers waits until someone agrees.',
    'Problems that are there already. Someone can still ask Flo about those.',
  ],
  'make-issues': [
    'Problems that someone took, and those that are there already.',
  ],
  'close-issues': ['Issues that people made.'],
} as Record<string, Array<string>>

/** Turns one on, or changes it. */
export function WatchSettings({ watch, ...common }: Props) {
  if (watch.name === 'make-issues')
    return <MakeIssues watch={watch} {...common} />
  if (watch.name === 'close-issues')
    return (
      <Asks
        watch={watch}
        details={{}}
        options=""
        ready
        changes={[watch.about]}
        {...common}
      />
    )
  return <LookInto watch={watch} {...common} />
}

function LookInto({ watch, ...common }: Props) {
  const { settings } = watch
  const [after, setAfter] = React.useState(settings?.after_minutes ?? 10)
  const [most, setMost] = React.useState(settings?.most_a_day ?? 5)
  return (
    <Asks
      watch={watch}
      details={{ after, most }}
      options={` --after ${after}m --most ${most}`}
      ready={whole(after, 0, 1440) && whole(most, 1, 1000)}
      changes={[
        watch.about,
        'Each look counts towards the month’s limit of tokens.',
      ]}
      {...common}
    >
      <Numbers>
        <NumberField
          label="Minutes to wait first"
          value={after}
          onChange={setAfter}
          least={0}
          most={1440}
        >
          Many problems are over by themselves.
        </NumberField>
        <NumberField
          label="At most a day"
          value={most}
          onChange={setMost}
          least={1}
          most={1000}
        />
      </Numbers>
    </Asks>
  )
}

function MakeIssues({ watch, env, ...common }: Props) {
  const { settings } = watch
  const trackers = useTrackers(env, true)
  const where = useWhere(env, trackers, settings)
  const [after, setAfter] = React.useState(settings?.after_hours ?? 24)
  const [most, setMost] = React.useState(settings?.most_a_day ?? 5)
  const { tracker, place } = where
  return (
    <Asks
      env={env}
      watch={watch}
      details={{ after, most, tracker: tracker?.name, place }}
      options={` --in ${tracker?.name ?? 'github'}:${place ?? '…'} --after ${after}h --most ${most}`}
      ready={Boolean(
        tracker &&
        !tracker.needs &&
        place &&
        whole(after, 0, 8760) &&
        whole(most, 1, 1000),
      )}
      changes={[watch.about, ...(tracker ? [tracker.readers] : [])]}
      {...common}
    >
      {trackers.length ? (
        <WhereFields where={where} />
      ) : (
        <Said>
          No tracker is installed. The packages phlo-github and phlo-jira bring
          one.
        </Said>
      )}
      <Numbers>
        <NumberField
          label="Hours to wait first"
          value={after}
          onChange={setAfter}
          least={0}
          most={8760}
        >
          It makes no issue when someone takes the problem before that.
        </NumberField>
        <NumberField
          label="At most a day"
          value={most}
          onChange={setMost}
          least={1}
          most={1000}
        />
      </Numbers>
    </Asks>
  )
}

function Asks({
  watch,
  details,
  options,
  ready,
  changes,
  children,
  ...common
}: Props & {
  details: Record<string, unknown>
  /** What the command takes besides the name. */
  options: string
  ready: boolean
  changes: Array<string>
  children?: React.ReactNode
}) {
  return (
    <HostChangeDialog
      change={{
        kind: 'upkeep.watch',
        details: { job: watch.name, on: true, ...details },
        title: watch.title,
        changes,
        stays: stays[watch.name] ?? [],
        command: `phlo upkeep set ${watch.name}${options}`,
        action: watch.when ? 'Change it' : 'Turn it on',
        doing: 'Saving it',
        done: 'It is on.',
      }}
      ready={ready}
      {...common}
    >
      {children}
    </HostChangeDialog>
  )
}

export const WatchOff = ({ watch, ...common }: Props) => (
  <HostChangeDialog
    change={{
      kind: 'upkeep.watch',
      details: { job: watch.name, on: false },
      title: `Turn off: ${watch.title}`,
      changes: ['phlo leaves this to people from now on.'],
      stays: ['What it did until now.'],
      command: `phlo upkeep set ${watch.name} --off`,
      action: 'Turn it off',
      doing: 'Turning it off',
      done: 'It is off.',
    }}
    {...common}
  />
)

const Numbers = ({ children }: { children: React.ReactNode }) => (
  <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">{children}</div>
)

function NumberField({
  label,
  value,
  onChange,
  least,
  most,
  children,
}: {
  label: string
  value: number
  onChange: (value: number) => void
  least: number
  most: number
  children?: React.ReactNode
}) {
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Input
        type="number"
        min={least}
        max={most}
        value={Number.isNaN(value) ? '' : value}
        onChange={(event) => onChange(event.target.valueAsNumber)}
      />
      {children ? <FieldDescription>{children}</FieldDescription> : null}
    </Field>
  )
}

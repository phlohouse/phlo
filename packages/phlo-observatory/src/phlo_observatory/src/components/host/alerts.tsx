/** Who hears about it when something goes wrong, and turning that on or off. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { DesktopChoice } from '@/components/notifications/desktop'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { isPlaceFilledIn, valuesFor } from '@/lib/alert-places'
import { getAlertPlaces } from '@/lib/data/api/host'
import { readAgain, useRead } from '@/lib/use-read'
import type { HostChange } from '@/components/host/change-dialog'
import type { AlertValues } from '@/lib/alert-places'
import type {
  AlertField,
  AlertPlace,
  AlertPlacesLook,
  Alerts,
} from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { Read } from '@/lib/use-read'

/** The list behind the bell, which is Observatory's own. */
const HERE = 'observatory'

const restarts =
  'The services that run your loads restart, which takes about half a minute. A load that is going on right now is cut off and shows as failed.'
const nothingRestarts =
  'Your tables, and when they load. Nothing restarts, so a load that is going on goes on.'

const showHere: HostChange = {
  kind: 'alerts.observatory.on',
  details: {},
  title: 'Tell me when something goes wrong',
  changes: [
    'Alerts show behind the bell in the menu, for everyone who uses this lakehouse. The first one is a test.',
    'You hear about broken checks, loads of an unusual size, files that do not come, failed backups and services that are down. Failed runs are there already.',
  ],
  stays: [nothingRestarts],
  command: 'phlo alerts on --observatory',
  action: 'Turn it on',
  doing: 'Turning alerts on',
  done: 'Alerts are on. The first one, a test, is behind the bell.',
}

const sendThem = (
  place?: AlertPlace,
  values: AlertValues = {},
): HostChange => ({
  kind: 'alerts.on',
  details: place ? { place: place.name, values: JSON.stringify(values) } : {},
  title: 'Tell me when something goes wrong',
  changes: [
    'phlo sends a test there first. If it does not arrive, nothing changes.',
    'You hear about failed runs, broken checks, loads of an unusual size, files that do not come, failed backups and services that are down.',
    restarts,
  ],
  stays: ['Your tables, and when they load.'],
  command: place ? `phlo alerts on --place ${place.name}` : 'phlo alerts on',
  action: 'Send the test and turn it on',
  doing: 'Turning alerts on',
  done: 'Alerts are on. The test is in the place you chose.',
})

const stopHere: HostChange = {
  kind: 'alerts.observatory.off',
  details: {},
  title: 'Stop showing alerts in Observatory',
  changes: ['New alerts no longer show behind the bell, for anyone.'],
  stays: [
    'Failed loads still show there.',
    'Alerts that go somewhere else still do.',
    nothingRestarts,
  ],
  command: 'phlo alerts off --observatory',
  action: 'Stop showing them',
  doing: 'Turning them off here',
  done: 'Alerts no longer show here.',
}

const stopSending: HostChange = {
  kind: 'alerts.address.off',
  details: {},
  title: 'Stop sending alerts',
  changes: [
    'phlo sends nothing there any more and forgets the address.',
    restarts,
  ],
  stays: ['You still see what went wrong here, on Home and behind the bell.'],
  command: 'phlo alerts off --address',
  action: 'Stop sending them',
  doing: 'Turning them off there',
  done: 'Alerts no longer go there.',
}

const sendTest: HostChange = {
  kind: 'alerts.test',
  details: {},
  title: 'Send a test',
  changes: ['One message goes to each place that alerts go to.'],
  stays: ['Everything else.'],
  command: 'phlo alerts test',
  action: 'Send it',
  doing: 'Sending it',
  done: 'It was accepted there. Have a look.',
}

const others = {
  'stop-here': stopHere,
  'stop-sending': stopSending,
  test: sendTest,
}
type Does = 'on' | keyof typeof others

function WhereTheyGo({ alerts }: { alerts: Alerts }) {
  return (
    <>
      {alerts.observatory ? (
        <Said tone="ok">Alerts show here, behind the bell in the menu.</Said>
      ) : null}
      {alerts.away ? (
        <Said tone="ok">
          {alerts.to
            ? `Alerts go to ${alerts.to}.`
            : 'Alerts go to the address in phlo.yaml.'}
        </Said>
      ) : null}
    </>
  )
}

export function AlertsSetting({
  env,
  alerts,
  helperRuns,
}: {
  env: Env
  /** Null for someone who may not change it. */
  alerts: Alerts | null
  helperRuns: boolean
}) {
  const [open, setOpen] = React.useState<Does | null>(null)
  if (!alerts)
    return (
      <p className="m-0 text-text-2">
        An admin can have phlo tell people here, and in other places too.
      </p>
    )
  const own = !alerts.by_hand
  return (
    <>
      <WhereTheyGo alerts={alerts} />
      <div className="flex flex-wrap gap-2">
        {own && !(alerts.observatory && alerts.away) ? (
          <Button variant="outline" onClick={() => setOpen('on')}>
            {alerts.observatory
              ? 'Tell me somewhere else too'
              : alerts.away
                ? 'Tell me here too'
                : 'Tell me when something goes wrong'}
          </Button>
        ) : null}
        {alerts.on ? (
          <Button variant="outline" onClick={() => setOpen('test')}>
            Send a test
          </Button>
        ) : null}
        {own && alerts.observatory ? (
          <Button variant="outline" onClick={() => setOpen('stop-here')}>
            Stop showing them here
          </Button>
        ) : null}
        {own && alerts.away ? (
          <Button variant="outline" onClick={() => setOpen('stop-sending')}>
            Stop sending them
          </Button>
        ) : null}
      </div>
      {open ? (
        <AlertsDialog
          env={env}
          does={open}
          alerts={alerts}
          helperRuns={helperRuns}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </>
  )
}

/** The places that alerts can go and do not go yet. */
function useOffered(env: Env, needed: boolean, alerts: Alerts | null) {
  const look = useRead(
    ['alert-places', env],
    () => getAlertPlaces({ data: { env } }),
    needed,
    { every: (seen) => (seen?.looking && !seen.result ? 1000 : undefined) },
  )
  const taken = (name: string) =>
    name === HERE ? alerts?.observatory : alerts?.away
  const offered = look.value?.result?.places.filter(({ name }) => !taken(name))
  return { look, offered }
}

/** Turns alerts on or off in one place, or tries them. */
export function AlertsDialog({
  env,
  does,
  alerts = null,
  helperRuns,
  onClose,
}: {
  env: Env
  does: Does
  /** Where they go already, which is then no choice. */
  alerts?: Alerts | null
  helperRuns: boolean
  onClose: () => void
}) {
  const router = useRouter()
  // As it was when this opened. Once it is done, the place that was picked must not leave the list.
  const [before] = React.useState(alerts)
  const { look, offered } = useOffered(env, does === 'on', before)
  const [picked, setPicked] = React.useState<string>()
  const [typed, setTyped] = React.useState<AlertValues>({})
  const place = offered?.find(({ name }) => name === picked) ?? offered?.[0]
  const values = place ? valuesFor(place, typed) : {}
  const change =
    does !== 'on'
      ? others[does]
      : place?.name === HERE
        ? showHere
        : sendThem(place, values)
  return (
    <HostChangeDialog
      env={env}
      change={change}
      helperRuns={helperRuns}
      ready={
        does !== 'on' || (place !== undefined && isPlaceFilledIn(place, values))
      }
      onClose={onClose}
      onDone={() => {
        void readAgain('home-alerts', env)
        void readAgain('unread', env)
        void router.invalidate()
      }}
    >
      {does !== 'on' ? null : place && offered ? (
        <Where
          env={env}
          offered={offered}
          place={place}
          values={values}
          onPick={(name) => {
            setPicked(name)
            setTyped({})
          }}
          onType={(name, value) => setTyped({ ...typed, [name]: value })}
        />
      ) : helperRuns ? (
        <Nowhere look={look} />
      ) : null}
    </HostChangeDialog>
  )
}

/** While there is no place to pick: why that is. */
function Nowhere({ look }: { look: Read<AlertPlacesLook | null> }) {
  if (look.value?.result)
    return (
      <Said>
        Nothing that is installed can send alerts there. More packages are
        listed by:
        <CommandLine command="phlo packages search alerting" />
      </Said>
    )
  const problem = look.error ?? look.value?.said
  return problem ? (
    <Said tone="bad">phlo could not see where alerts can go. {problem}</Said>
  ) : (
    <Said>phlo is looking at where alerts can go.</Said>
  )
}

function Where({
  env,
  offered,
  place,
  values,
  onPick,
  onType,
}: {
  env: Env
  offered: Array<AlertPlace>
  place: AlertPlace
  values: AlertValues
  onPick: (name: string) => void
  onType: (name: string, value: string) => void
}) {
  return (
    <div className="flex flex-col gap-3">
      <Field>
        <FieldLabel>Where</FieldLabel>
        <Select
          aria-label="Where"
          value={place.name}
          onValueChange={onPick}
          options={offered.map(({ name, label }) => ({ value: name, label }))}
        />
      </Field>
      {place.name === HERE ? <DesktopChoice env={env} /> : null}
      <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
        {place.fields.map((field) => (
          <OneField
            key={`${place.name} ${field.name}`}
            field={field}
            // Short ones stand beside each other.
            wide={
              ['link', 'emails'].includes(field.kind) ||
              place.fields.length === 1
            }
            value={values[field.name]}
            onChange={(value) => onType(field.name, value)}
          />
        ))}
      </div>
    </div>
  )
}

const inputs: Record<AlertField['kind'], React.ComponentProps<typeof Input>> = {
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
  field: AlertField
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

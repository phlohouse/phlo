/** Who hears about it when something goes wrong, and turning that on or off. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { DesktopChoice } from '@/components/notifications/desktop'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { alertAddress, emptyAlertForm } from '@/lib/alert-address'
import { readAgain } from '@/lib/use-read'
import type { HostChange } from '@/components/host/change-dialog'
import type { AlertForm, AlertPlace } from '@/lib/alert-address'
import type { Alerts } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const places: Array<{ value: AlertPlace; label: string }> = [
  { value: 'observatory', label: 'Here in Observatory' },
  { value: 'slack', label: 'A Slack channel' },
  { value: 'email', label: 'Email' },
  { value: 'web', label: 'Another web address' },
]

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

const sendThem = (url: string | null): HostChange => ({
  kind: 'alerts.on',
  details: { url: url ?? '' },
  title: 'Tell me when something goes wrong',
  changes: [
    'phlo sends a test there first. If it does not arrive, nothing changes.',
    'You hear about failed runs, broken checks, loads of an unusual size, files that do not come, failed backups and services that are down.',
    restarts,
  ],
  stays: ['Your tables, and when they load.'],
  command: 'phlo alerts on',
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
        An admin can have phlo tell people here, by email or in a chat too.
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
              ? 'Tell me by email or in a chat'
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
  const offered = places.filter(({ value }) =>
    value === 'observatory' ? !alerts?.observatory : !alerts?.away,
  )
  const [form, setForm] = React.useState<AlertForm>({
    ...emptyAlertForm,
    place: offered[0]?.value ?? emptyAlertForm.place,
  })
  const here = form.place === 'observatory'
  const url = alertAddress(form)
  const change = does !== 'on' ? others[does] : here ? showHere : sendThem(url)
  return (
    <HostChangeDialog
      env={env}
      change={change}
      helperRuns={helperRuns}
      ready={does !== 'on' || here || url !== null}
      onClose={onClose}
      onDone={() => {
        void readAgain('home-alerts', env)
        void readAgain('unread', env)
        void router.invalidate()
      }}
    >
      {does === 'on' ? (
        <Where env={env} offered={offered} form={form} onChange={setForm} />
      ) : null}
    </HostChangeDialog>
  )
}

function Where({
  env,
  offered,
  form,
  onChange,
}: {
  env: Env
  offered: typeof places
  form: AlertForm
  onChange: (form: AlertForm) => void
}) {
  const text = (name: Exclude<keyof AlertForm, 'place'>) => ({
    value: form[name],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      onChange({ ...form, [name]: event.target.value }),
  })
  return (
    <div className="flex flex-col gap-3">
      <Field>
        <FieldLabel>Where</FieldLabel>
        <Select
          aria-label="Where"
          value={form.place}
          onValueChange={(place) => onChange({ ...form, place })}
          options={offered}
        />
      </Field>
      {form.place === 'observatory' ? (
        <DesktopChoice env={env} />
      ) : form.place === 'email' ? (
        <>
          <Field>
            <FieldLabel>Send to</FieldLabel>
            <Input
              type="email"
              multiple
              autoComplete="email"
              placeholder="you@example.com"
              {...text('to')}
            />
            <FieldDescription>
              For several people, put a comma between them.
            </FieldDescription>
          </Field>
          <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-3">
            <Field>
              <FieldLabel>Mail server</FieldLabel>
              <Input placeholder="mail.example.com" {...text('server')} />
            </Field>
            <Field>
              <FieldLabel>Port</FieldLabel>
              <Input inputMode="numeric" {...text('port')} />
            </Field>
          </div>
          <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
            <Field>
              <FieldLabel optional>User name</FieldLabel>
              <Input autoComplete="off" {...text('user')} />
            </Field>
            <Field>
              <FieldLabel optional>Password</FieldLabel>
              <Input
                type="password"
                autoComplete="new-password"
                {...text('password')}
              />
            </Field>
          </div>
          <p className="m-0 text-[12.5px] leading-snug text-muted-foreground">
            Your mail provider’s help pages have these, often under “SMTP”. phlo
            keeps the password with the project’s other secrets.
          </p>
        </>
      ) : (
        <Field>
          <FieldLabel>
            {form.place === 'slack' ? 'The channel’s webhook' : 'Address'}
          </FieldLabel>
          <Input
            type="url"
            autoComplete="off"
            placeholder={
              form.place === 'slack'
                ? 'https://hooks.slack.com/services/…'
                : 'https://example.com/hook'
            }
            {...text('link')}
          />
          <FieldDescription>
            {form.place === 'slack' ? (
              <>
                Slack makes one for a channel:{' '}
                <a
                  href="https://api.slack.com/messaging/webhooks"
                  target="_blank"
                  rel="noreferrer"
                >
                  how to get it
                </a>
                . Anyone who has it can post there, so phlo keeps it with the
                project’s secrets.
              </>
            ) : (
              'phlo posts each alert there as JSON.'
            )}
          </FieldDescription>
        </Field>
      )}
    </div>
  )
}

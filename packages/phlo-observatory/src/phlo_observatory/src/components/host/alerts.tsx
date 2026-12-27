/** Who hears about it when something goes wrong, and turning that on or off. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { alertAddress, emptyAlertForm } from '@/lib/alert-address'
import type { HostChange } from '@/components/host/change-dialog'
import type { AlertForm, AlertPlace } from '@/lib/alert-address'
import type { Alerts } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const places: Array<{ value: AlertPlace; label: string }> = [
  { value: 'slack', label: 'A Slack channel' },
  { value: 'email', label: 'Email' },
  { value: 'web', label: 'Another web address' },
]

const watched =
  'The services that run your loads restart, which takes about half a minute. A load that is going on right now is cut off and shows as failed.'

const turnOn = (url: string | null): HostChange => ({
  kind: 'alerts.on',
  details: { url: url ?? '' },
  title: 'Tell me when something goes wrong',
  changes: [
    'phlo sends a test there first. If it does not arrive, nothing changes.',
    'You hear about failed runs, broken checks, loads of an unusual size, files that do not come, failed backups and services that are down.',
    watched,
  ],
  stays: ['Your tables, and when they load.'],
  command: 'phlo alerts on',
  action: 'Send the test and turn it on',
  doing: 'Turning alerts on',
  done: 'Alerts are on. The test is in the place you chose.',
})

const turnOff: HostChange = {
  kind: 'alerts.off',
  details: {},
  title: 'Turn alerts off',
  changes: [
    'phlo tells nobody when something goes wrong, for any table, and forgets the address.',
    watched,
  ],
  stays: ['You still see what went wrong here, on Home and beside Runs.'],
  command: 'phlo alerts off',
  action: 'Turn alerts off',
  doing: 'Turning alerts off',
  done: 'Alerts are off.',
}

const sendTest: HostChange = {
  kind: 'alerts.test',
  details: {},
  title: 'Send a test',
  changes: ['One message goes to the place alerts go to.'],
  stays: ['Everything else.'],
  command: 'phlo alerts test',
  action: 'Send it',
  doing: 'Sending it',
  done: 'It was accepted there. Have a look.',
}

type Does = 'on' | 'off' | 'test'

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
        An admin can have phlo tell people by email or in a chat too.
      </p>
    )
  return (
    <>
      {alerts.on ? (
        <Said tone="ok">
          {alerts.to
            ? `phlo tells you too: ${alerts.to}.`
            : 'phlo tells you too, at the address in phlo.yaml.'}
        </Said>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {alerts.on ? (
          <>
            <Button variant="outline" onClick={() => setOpen('test')}>
              Send a test
            </Button>
            {alerts.by_hand ? null : (
              <Button variant="outline" onClick={() => setOpen('off')}>
                Turn alerts off
              </Button>
            )}
          </>
        ) : (
          <Button variant="outline" onClick={() => setOpen('on')}>
            Tell me by email or in a chat
          </Button>
        )}
      </div>
      {open ? (
        <AlertsDialog
          env={env}
          does={open}
          helperRuns={helperRuns}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </>
  )
}

/** Turns alerts on or off, or tries them. */
export function AlertsDialog({
  env,
  does,
  helperRuns,
  onClose,
}: {
  env: Env
  does: Does
  helperRuns: boolean
  onClose: () => void
}) {
  const router = useRouter()
  const [form, setForm] = React.useState<AlertForm>(emptyAlertForm)
  const url = alertAddress(form)
  return (
    <HostChangeDialog
      env={env}
      change={does === 'on' ? turnOn(url) : does === 'off' ? turnOff : sendTest}
      helperRuns={helperRuns}
      ready={does !== 'on' || url !== null}
      onClose={onClose}
      onDone={() => void router.invalidate()}
    >
      {does === 'on' ? <Where form={form} onChange={setForm} /> : null}
    </HostChangeDialog>
  )
}

function Where({
  form,
  onChange,
}: {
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
          options={places}
        />
      </Field>
      {form.place === 'email' ? (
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

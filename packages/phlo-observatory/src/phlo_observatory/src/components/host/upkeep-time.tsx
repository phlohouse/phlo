/** Asks when phlo does one of its own jobs. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { cronOf, timingOf } from '@/lib/upkeep'
import type { UpkeepJob } from '@/lib/data/api/upkeep'
import type { Often } from '@/lib/upkeep'
import type { Env } from '@/lib/data/types'

type Common = {
  env: Env
  job: UpkeepJob
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}

const often: Array<{ value: Often; label: string }> = [
  { value: 'day', label: 'Every day' },
  { value: 'week', label: 'Every week' },
  { value: 'own', label: 'On a schedule of my own' },
]
const weekdays = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
].map((label, day) => ({ value: String(day), label }))

export function UpkeepTime({
  job,
  zone,
  ...common
}: Common & { zone: string }) {
  const [timing, setTiming] = React.useState(timingOf(job.cron ?? job.usual))
  const set = (more: Partial<typeof timing>) =>
    setTiming({ ...timing, ...more })
  const cron = cronOf(timing)
  const verb = job.cron ? 'Change it' : 'Turn it on'
  return (
    <HostChangeDialog
      change={{
        kind: 'upkeep.set',
        details: { job: job.name, cron },
        title: job.title,
        changes: [`phlo does this by itself then. ${job.about}`],
        stays: ['Your runs and their schedules.'],
        command: `phlo upkeep set ${job.name} --at "${cron ?? job.usual}"`,
        action: verb,
        doing: 'Setting the time',
        done: 'It is set. phlo has to run at that time. A time that it misses is made up for once it is back.',
      }}
      ready={cron !== null}
      {...common}
    >
      <div className="grid gap-3 @min-[40rem]/page:grid-cols-2">
        <Field>
          <FieldLabel>How often</FieldLabel>
          <Select
            aria-label="How often"
            value={timing.often}
            onValueChange={(value) => set({ often: value })}
            options={often}
          />
        </Field>
        {timing.often === 'week' ? (
          <Field>
            <FieldLabel>On</FieldLabel>
            <Select
              aria-label="On"
              value={timing.weekday}
              onValueChange={(weekday) => set({ weekday })}
              options={weekdays}
            />
          </Field>
        ) : null}
        {timing.often === 'own' ? (
          <Field>
            <FieldLabel>Schedule</FieldLabel>
            <Input
              autoComplete="off"
              className="font-mono"
              value={timing.own}
              onChange={(event) => set({ own: event.target.value })}
            />
            <FieldDescription>
              A cron schedule: minute, hour, day, month, weekday. In {zone}{' '}
              time.
            </FieldDescription>
          </Field>
        ) : (
          <Field>
            <FieldLabel>At</FieldLabel>
            <Input
              type="time"
              value={timing.at}
              onChange={(event) => set({ at: event.target.value })}
            />
            <FieldDescription>In {zone} time.</FieldDescription>
          </Field>
        )}
      </div>
    </HostChangeDialog>
  )
}

export function UpkeepOff({ job, ...common }: Common) {
  return (
    <HostChangeDialog
      change={{
        kind: 'upkeep.set',
        details: { job: job.name, cron: null },
        title: `Turn off: ${job.title}`,
        changes: ['phlo only does this when someone asks for it.'],
        stays: ['What it did until now.'],
        command: `phlo upkeep set ${job.name} --off`,
        action: 'Turn it off',
        doing: 'Turning it off',
        done: 'It is off.',
      }}
      {...common}
    />
  )
}

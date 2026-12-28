/** Shows what starts a job by itself: whole-job schedules and per-asset crons. */
import { Mono } from '@/components/phlo/status'
import { describeCron } from '@/lib/notebook'
import { formatJobLabel } from '@/lib/utils'
import type { JobSchedule } from '@/lib/data/api/pipelines'

function cronText(item: { cron: string | null; timezone: string | null }) {
  return item.cron ? `${item.cron} (${item.timezone ?? 'UTC'})` : null
}

function stateText(schedule: JobSchedule) {
  if (schedule.status === 'RUNNING') return 'On'
  if (schedule.status === 'STOPPED') return 'Paused'
  return schedule.status
}

/** The times in words where they fit, and otherwise what the schedule is called. */
function startsWhen({ id, cron }: JobSchedule) {
  const words = cron && describeCron(cron)
  const said = words && words !== cron ? words : formatJobLabel(id)
  // Its times follow, so a name that is only those would say them twice.
  return said === cron ? null : <span title={id}>{said}: </span>
}

/** One line per cron: an automation lists the assets it starts, a schedule itself. */
export function JobSchedules({ schedules }: { schedules: Array<JobSchedule> }) {
  if (!schedules.length) return <>None configured</>
  return (
    <ul className="m-0 flex list-none flex-col gap-1 p-0">
      {schedules.flatMap((schedule) =>
        schedule.kind === 'automation'
          ? schedule.assets.map((asset) => (
              <li key={`${schedule.id}:${asset.asset_id}`}>
                <Mono>{asset.asset_id}</Mono>:{' '}
                {cronText(asset) ?? asset.condition ?? 'automation condition'} ·{' '}
                {stateText(schedule)}
              </li>
            ))
          : [
              <li key={schedule.id}>
                {startsWhen(schedule)}
                {cronText(schedule) ?? 'custom timing'} · {stateText(schedule)}
              </li>,
            ],
      )}
    </ul>
  )
}

/** A name that phlo made from the times is said as those times, in quotation marks. */
export function quoted(id: string) {
  const label = formatJobLabel(id)
  return label === id ? id : `“${label}”`
}

/** Names the change in full, since pausing an automation stops every asset it starts. */
export function scheduleConfirmation(schedule: JobSchedule, env: string) {
  const verb = schedule.status === 'RUNNING' ? 'pausing' : 'resuming'
  if (schedule.kind === 'schedule')
    return `I confirm ${verb} ${quoted(schedule.id)} in ${env}.`
  const assets = [
    ...schedule.assets.map((asset) => asset.asset_id),
    ...schedule.other_assets,
  ]
  const count = assets.length
  return `I confirm ${verb} the automatic runs of ${count} asset${count === 1 ? '' : 's'} in ${env}: ${assets.join(', ')}.`
}

export function scheduleActionLabel(schedule: JobSchedule) {
  const verb = schedule.status === 'RUNNING' ? 'Pause' : 'Resume'
  return `${verb} ${schedule.kind === 'automation' ? 'automatic runs' : quoted(schedule.id)}`
}

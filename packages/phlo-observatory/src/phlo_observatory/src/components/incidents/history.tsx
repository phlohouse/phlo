/** What people and phlo did about an incident, in order. */
import { useJobName } from '@/components/pipelines/job-name'
import { dayAndClock } from '@/lib/time'
import { Fold } from '@/components/ui/fold'
import { Said } from '@/components/ui/notice'
import { ListPad } from '@/components/ui/split'
import { eventWords } from './events'
import type { IncidentTimelineEvent } from '@/lib/data/api/incidents'

/** What someone wrote, when that is what the event holds. */
export const written = ({ payload }: IncidentTimelineEvent) =>
  [payload.text, payload.comment].find(
    (words): words is string => typeof words === 'string',
  )

export function IncidentHistory({
  timeline,
  zone,
}: {
  timeline: Array<IncidentTimelineEvent>
  zone: string
}) {
  const nameOf = useJobName()
  if (!timeline.length)
    return (
      <ListPad>
        <Said>Nothing has been done about it yet.</Said>
      </ListPad>
    )
  return (
    <ol className="m-0 list-none p-0 text-[13px]">
      {timeline.map((event) => {
        const { title, more, told } = eventWords(
          event.kind,
          event.payload,
          nameOf,
        )
        const words = written(event) ?? more
        return (
          <li
            key={event.id}
            className="flex flex-col gap-0.5 border-b border-line-soft px-3 py-1.5"
          >
            <span className="flex flex-wrap gap-x-2">
              <span className="mr-auto font-medium">{title}</span>
              <span className="text-[12.5px] text-muted-foreground">
                {event.actor_name}, {dayAndClock(event.occurred_at, zone)}
              </span>
            </span>
            {words ? <Said tone="info">{words}</Said> : null}
            {!words && !told && Object.keys(event.payload).length ? (
              <Fold title="What was recorded">
                <pre className="m-0 overflow-x-auto rounded-md bg-sunken p-2 font-mono text-[12px] whitespace-pre-wrap">
                  {JSON.stringify(event.payload, null, 2)}
                </pre>
              </Fold>
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}

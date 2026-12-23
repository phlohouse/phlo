/** How an incident was resolved, and what still has to be done after it. */
import * as React from 'react'
import { dayAndClock } from '@/lib/time'
import {
  clearIncidentOperationKey,
  createFollowUp,
  incidentOperationKey,
  updateFollowUp,
} from '@/lib/data/api/incidents'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { written } from './history'
import type {
  IncidentFollowUp,
  IncidentRecord,
  IncidentTimelineEvent,
} from '@/lib/data/api/incidents'
import type { Doing } from './detail'

export function FollowUps({
  env,
  incident,
  timeline,
  items,
  zone,
  pending,
  run,
}: Doing & {
  env: string
  incident: IncidentRecord
  timeline: Array<IncidentTimelineEvent>
  items: Array<IncidentFollowUp>
  zone: string
}) {
  const [what, setWhat] = React.useState('')
  const [due, setDue] = React.useState('')
  const { id } = incident
  const resolution = timeline
    .filter((event) => event.kind === 'resolution_comment')
    .flatMap((event) => written(event) ?? [])
  const tick = async (item: string, completed: boolean) => {
    const intent = `${item}:${completed}`
    await updateFollowUp({
      data: {
        env,
        id,
        follow_up_id: item,
        completed,
        idempotency_key: incidentOperationKey(
          env,
          id,
          'follow-up-update',
          intent,
        ),
      },
    })
    clearIncidentOperationKey(env, id, 'follow-up-update', intent)
  }
  const add = async (description: string, dueAt: string | null) => {
    const intent = `${description}:${dueAt}`
    await createFollowUp({
      data: {
        env,
        id,
        description,
        due_at: dueAt,
        idempotency_key: incidentOperationKey(
          env,
          id,
          'follow-up-create',
          intent,
        ),
      },
    })
    clearIncidentOperationKey(env, id, 'follow-up-create', intent)
  }
  return (
    <>
      {incident.status === 'resolved' ? (
        <Block title="How it was resolved">
          <Said tone="info" className="whitespace-pre-line">
            {resolution.join('\n') || 'Nobody has written how it was resolved.'}
          </Said>
        </Block>
      ) : null}
      <Block
        title="Left to do"
        aside={
          items.length
            ? `${items.filter((item) => item.completed_at).length} of ${items.length} done`
            : undefined
        }
      >
        {items.length ? (
          <ul className="m-0 flex list-none flex-col gap-1 p-0">
            {items.map((item) => (
              <li key={item.id} className="flex items-start gap-3">
                <CheckLine
                  className="min-w-0 flex-1"
                  checked={item.completed_at !== null}
                  disabled={pending}
                  onCheckedChange={(done) =>
                    void run(() => tick(item.id, done))
                  }
                >
                  <span
                    className={
                      item.completed_at
                        ? 'text-muted-foreground line-through'
                        : ''
                    }
                  >
                    {item.description}
                  </span>
                </CheckLine>
                {item.due_at ? (
                  <span className="text-[12.5px] text-muted-foreground">
                    by {dayAndClock(item.due_at, zone)}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <Said>Nothing is left to do.</Said>
        )}
        <form
          className="mt-2 flex flex-col gap-1.5 sm:flex-row"
          onSubmit={(event) => {
            event.preventDefault()
            void run(
              () =>
                add(
                  what.trim(),
                  due ? new Date(`${due}T00:00:00`).toISOString() : null,
                ),
              () => {
                setWhat('')
                setDue('')
              },
            )
          }}
        >
          <Input
            aria-label="Something to do"
            required
            value={what}
            onChange={(event) => setWhat(event.target.value)}
            placeholder="Something to do"
          />
          <Input
            aria-label="When it has to be done"
            type="date"
            value={due}
            onChange={(event) => setDue(event.target.value)}
            className="sm:w-40"
          />
          <Button type="submit" disabled={pending || !what.trim()}>
            Add
          </Button>
        </form>
      </Block>
    </>
  )
}

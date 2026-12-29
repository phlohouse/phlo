/** What people did with a change and said about it, oldest first, with room for more. */
import * as React from 'react'
import { commentOnChange } from '@/lib/data/api/changes'
import { tableOf } from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { moment, useTimeZone } from '@/lib/time'
import { ActionButton } from '@/components/phlo/action-button'
import { Avatar } from '@/components/ui/avatar'
import { Input } from '@/components/ui/input'
import { Block } from '@/components/ui/split'
import type { Acts } from '@/components/changes/use-change'
import type { Change } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

type Event = { by: string; at: string; did: string; said?: string | null }

function events(change: Change): Array<Event> {
  const { asked, decision, live, undone } = change
  return [
    { by: change.by, at: change.created_at, did: 'wrote it' },
    ...(asked ? [{ ...asked, did: 'asked for a review' }] : []),
    ...(decision
      ? [
          {
            ...decision,
            did: `${decision.approved ? 'approved it' : 'asked for a change'}${decision.outdated ? ', before the text changed again' : ''}`,
          },
        ]
      : []),
    ...change.comments.map(({ text, ...comment }) => ({
      ...comment,
      did: '',
      said: text,
    })),
    ...Object.entries(change.undone_models).map(([model, step]) => ({
      by: step.by,
      at: step.at,
      did: `undid ${tableOf(model)}`,
    })),
    ...(live ? [{ by: live.by, at: live.at, did: 'put it live' }] : []),
    ...(undone ? [{ by: undone.by, at: undone.at, did: 'undid it' }] : []),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
}

export function Talk({
  env,
  change,
  acts,
}: {
  env: Env
  change: Change
  acts: Acts
}) {
  const zone = useTimeZone()
  const [text, setText] = React.useState('')
  return (
    <Block title="What people did and said">
      <ol className="m-0 flex list-none flex-col gap-2.5 p-0 text-[13px]">
        {events(change).map((event) => (
          <li key={`${event.at}:${event.did}`} className="flex gap-2.5">
            <Avatar initials={event.by.charAt(0).toUpperCase()} size="sm" />
            <div className="min-w-0 flex-1">
              <span>{event.by}</span>{' '}
              <span className="text-muted-foreground">
                {event.did ? `${event.did}, ` : ''}
                {moment(event.at, zone, Date.now())}
              </span>
              {event.said ? (
                <p className="m-0 leading-normal [overflow-wrap:anywhere] whitespace-pre-line text-text-2">
                  {event.said}
                </p>
              ) : null}
            </div>
          </li>
        ))}
      </ol>
      {isOpen(change) ? (
        <form
          className="mt-2.5 flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (text.trim())
              void acts
                .act(() =>
                  commentOnChange({ data: { env, id: change.id, text } }),
                )
                .then((went) => went && setText(''))
          }}
        >
          <Input
            aria-label="Say something about it"
            placeholder="Ask something, or leave a note"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <ActionButton
            operation="v1_change_comment"
            type="submit"
            variant="outline"
            disabled={acts.busy || !text.trim()}
          >
            Send
          </ActionButton>
        </form>
      ) : null}
    </Block>
  )
}

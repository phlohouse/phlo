/** What goes with a whole change: what it is for, what a try checked, what people said, and its copy. */
import * as React from 'react'
import { deleteTry } from '@/lib/data/api/changes'
import { changeTitle, verdicts } from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { day, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { CommandLine } from '@/components/activity/command-line'
import { Talk } from '@/components/changes/talk'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, ListStrip } from '@/components/ui/split'
import type { Moves } from '@/components/changes/use-moves'
import type { Change, ChangeTry } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

/** The first line is the title of the change, so this is also how it gets another name. */
function WhatFor({
  change,
  moves,
  busy,
}: {
  change: Change
  moves: Moves
  busy: boolean
}) {
  const [note, setNote] = React.useState<string | null>(null)
  const open = isOpen(change)
  if (!open && !change.note) return null
  return (
    <Block
      title="What it is for"
      aside={
        open && note === null ? (
          <ActionButton
            operation="v1_change_edit"
            variant="link"
            disabled={busy}
            onClick={() => setNote(change.note)}
          >
            {change.note ? 'Change it' : 'Write it'}
          </ActionButton>
        ) : undefined
      }
    >
      {note === null ? (
        <p className="m-0 leading-normal [overflow-wrap:anywhere] whitespace-pre-line text-text-2">
          {change.note || 'Nobody has said. Who reviews it reads this first.'}
        </p>
      ) : (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            void moves.say(note).then((went) => went && setNote(null))
          }}
        >
          <Textarea
            aria-label="What is it for? The first line is its title."
            placeholder={changeTitle(change)}
            rows={4}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
          <span className="flex items-center gap-2">
            <Button type="submit" size="sm" disabled={moves.busy}>
              Save
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setNote(null)}>
              Cancel
            </Button>
            <span className="text-[12.5px] text-muted-foreground">
              The first line is its title.
            </span>
          </span>
        </form>
      )}
    </Block>
  )
}

function Checked({ run }: { run: ChangeTry }) {
  const found = verdicts(run)
  if (!found.length) return null
  return (
    <Block title="Checked for you">
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {found.map(({ tone, words, about }) => (
          <li key={words} className="flex gap-2">
            <span className="flex h-5 items-center">
              <StateMark tone={tone} />
            </span>
            <span className="min-w-0 [overflow-wrap:anywhere]">
              {words}
              {about ? (
                <span className="text-muted-foreground">. {about}</span>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
      {run.warnings.map((warning) => (
        <Notice key={warning} tone="warn" className="mt-2">
          {warning}
        </Notice>
      ))}
    </Block>
  )
}

function Copy({
  env,
  change,
  run,
  moves,
}: {
  env: Env
  change: Change
  run: ChangeTry
  moves: Moves
}) {
  const zone = useTimeZone()
  const [deleting, setDeleting] = React.useState<string | null>(null)
  const going = deleting === run.name
  useRefresh(3, going)
  if (run.status === 'running') return null
  return (
    <Block
      title="The private copy"
      aside={
        <ActionButton
          operation="v1_change_try_delete"
          variant="link"
          disabled={moves.busy || going}
          onClick={() =>
            void moves
              .act(() =>
                deleteTry({ data: { env, id: change.id, name: run.name } }),
              )
              .then((went) => went && setDeleting(run.name))
          }
        >
          {going ? 'Being deleted…' : 'Delete it now'}
        </ActionButton>
      }
    >
      <p className="m-0 leading-normal text-text-2">
        {run.partition ? `Built for ${run.partition}. ` : ''}Kept until{' '}
        {day(run.expires_at, zone)}, then deleted. The live tables were only
        read.
      </p>
    </Block>
  )
}

export function AboutChange({
  env,
  change,
  run,
  moves,
  busy,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
  moves: Moves
  busy: boolean
}) {
  return (
    <>
      <ListStrip title="About this change" />
      <WhatFor change={change} moves={moves} busy={busy} />
      {run?.current ? <Checked run={run} /> : null}
      <Talk env={env} change={change} acts={moves} />
      {run ? <Copy env={env} change={change} run={run} moves={moves} /> : null}
      <Block title="From a terminal">
        <CommandLine command={`phlo change show ${change.id}`} />
      </Block>
    </>
  )
}

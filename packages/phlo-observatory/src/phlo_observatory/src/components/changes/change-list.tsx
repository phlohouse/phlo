/** What a change holds, what was built from it, and what was left out of it. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { CircleDashedIcon, PlusIcon } from 'lucide-react'
import { furtherTables, modelState, tableOf, tableWords } from '@/lib/changes'
import { mostModels, takeBack } from '@/lib/data/api/changes'
import { isOpen } from '@/lib/models'
import { counted, errorWords, number } from '@/lib/words'
import { setInto } from '@/components/changes/which-change'
import { ActionButton } from '@/components/phlo/action-button'
import { Button, buttonVariants } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Said } from '@/components/ui/notice'
import { ListPad, ListStrip, PickLine, PickLines } from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import type { Moves } from '@/components/changes/use-moves'
import type { Change, ChangeTry, TriedTable } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

const shownTables = 12

/** Leads to where a model is written, which is then put in this change. */
function AddModel({ env, change }: { env: Env; change: Change }) {
  const go = () => setInto(env, change.id)
  return (
    <IfPage name="models">
      <DropdownMenu>
        <DropdownMenuTrigger
          className={buttonVariants({ variant: 'outline', size: 'sm' })}
        >
          <PlusIcon /> Add a model
        </DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem
            render={<Link to="/models" search={{ env }} onClick={go} />}
          >
            Change one that is there
          </DropdownMenuItem>
          <IfPage name="query">
            <DropdownMenuItem
              render={<Link to="/query" search={{ env }} onClick={go} />}
            >
              Write a new one as a query
            </DropdownMenuItem>
          </IfPage>
          <DropdownMenuItem
            render={
              <Link to="/models" search={{ env, ideas: true }} onClick={go} />
            }
          >
            Pick one that phlo suggests
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </IfPage>
  )
}

/** Starts a change with a model that was left out of one that is finished. */
export function useStartWith(env: Env, change: Change) {
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const start = async (model: string) => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await takeBack({ data: { env, id: change.id, model } })
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, start }
}

function LeftOutPad({
  env,
  change,
  moves,
}: {
  env: Env
  change: Change
  moves: Moves
}) {
  const starting = useStartWith(env, change)
  const only = change.left_out.length === 1 ? change.left_out[0] : null
  if (isOpen(change))
    return (
      <ListPad>
        <Said>
          {only ? 'It stays' : 'They stay'} here until you delete{' '}
          {only ? 'it' : 'them'}. Putting the others live doesn’t lose{' '}
          {only ? 'it' : 'them'}.
        </Said>
      </ListPad>
    )
  return (
    <ListPad className="flex flex-col items-start gap-2 py-3">
      <Said>
        {only
          ? 'It didn’t go live, and is still here.'
          : 'They didn’t go live, and are still here. Pick one to go on with it.'}
      </Said>
      {only ? (
        <span className="flex gap-1.5">
          <ActionButton
            operation="v1_change_take_back"
            size="sm"
            variant="outline"
            disabled={starting.busy}
            onClick={() => void starting.start(only.model)}
          >
            Start a change with it
          </ActionButton>
          <ActionButton
            operation="v1_change_left_out_delete"
            size="sm"
            variant="ghost"
            disabled={moves.busy}
            onClick={() => void moves.deleteLeftOut(only.model)}
          >
            Delete it
          </ActionButton>
        </span>
      ) : null}
      <Said tone="bad">{starting.error}</Said>
    </ListPad>
  )
}

const strips: Partial<Record<Change['state'], string>> = {
  live: 'Live',
  undone: 'Undone',
  thrown_away: 'What it held',
}

/** How a finished change went, above its models. */
function Whole({
  change,
  picked,
  onPick,
}: {
  change: Change
  picked: boolean
  onPick: () => void
}) {
  const words =
    change.state === 'thrown_away'
      ? 'It never went live'
      : change.undone
        ? 'What was put back'
        : 'What went live, and what is worth doing next'
  const failed = change.live?.build === 'failed' && !change.undone
  const tone = failed ? 'bad' : change.state === 'live' ? 'ok' : 'none'
  return (
    <PickLines label="The whole change">
      <PickLine
        mark={<StateMark tone={tone} />}
        title="How it went"
        picked={picked}
        onPick={onPick}
      >
        {words}
      </PickLine>
    </PickLines>
  )
}

/** What can be done to the whole of an open change. */
function ListActs({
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
    <ListPad className="flex flex-wrap items-center gap-1.5">
      {change.builds && change.models.length < mostModels ? (
        <AddModel env={env} change={change} />
      ) : null}
      {change.builds && run?.current ? (
        <ActionButton
          operation="v1_change_try"
          size="sm"
          variant="ghost"
          disabled={busy}
          onClick={() => void moves.tryIt()}
        >
          Try again
        </ActionButton>
      ) : null}
      <ActionButton
        operation="v1_change_throw_away"
        size="sm"
        variant="ghost"
        className="ml-auto"
        disabled={busy}
        onClick={() => void moves.throwAway()}
      >
        Throw it away
      </ActionButton>
    </ListPad>
  )
}

/** The tables built from its models. Those that stay the same come last. */
function Further({
  tables: all,
  picked,
  onPick,
}: {
  tables: Array<TriedTable>
  picked: string | null
  onPick: (name: string) => void
}) {
  const [more, setMore] = React.useState(false)
  const tables = all.sort((a, b) => Number(a.same) - Number(b.same))
  const shown = more ? tables : tables.slice(0, shownTables)
  if (!tables.length) return null
  return (
    <>
      <ListStrip title="Built from them">
        {counted(tables.length, 'table')}
      </ListStrip>
      <PickLines label="Tables built from them">
        {shown.map((table) => (
          <PickLine
            key={table.table}
            mark={<StateMark tone={table.same ? 'none' : 'ok'} />}
            title={tableOf(table.table)}
            picked={picked === table.table}
            onPick={() => onPick(table.table)}
          >
            {tableWords(table)}
          </PickLine>
        ))}
      </PickLines>
      {tables.length > shown.length ? (
        <ListPad>
          <Button variant="link" onClick={() => setMore(true)}>
            Show {counted(tables.length - shown.length, 'more', 'more')}
          </Button>
        </ListPad>
      ) : null}
    </>
  )
}

export function ChangeList({
  env,
  change,
  run,
  moves,
  busy,
  picked,
  onPick,
}: {
  env: Env
  change: Change
  run: ChangeTry | null
  moves: Moves
  busy: boolean
  /** The model or table that is open, or null for the whole change. */
  picked: string | null
  onPick: (name: string | null) => void
}) {
  const open = isOpen(change)
  const { models, left_out: leftOut } = change
  const kept = models.filter(({ undone }) => !undone).length
  return (
    <>
      {open ? null : (
        <Whole
          change={change}
          picked={picked === null}
          onPick={() => onPick(null)}
        />
      )}
      <ListStrip title={strips[change.state] ?? 'In this change'}>
        {change.state === 'live' && kept < models.length
          ? `${number(kept)} of ${counted(models.length, 'model')}`
          : counted(models.length, 'model')}
      </ListStrip>
      <PickLines label="Models of this change">
        {models.map((item) => {
          const state = modelState(change, item, run)
          return (
            <PickLine
              key={item.model}
              mark={<StateMark tone={state.tone} />}
              title={tableOf(item.model)}
              when={item.new ? 'New' : 'Changed'}
              picked={picked === item.model}
              onPick={() => onPick(item.model)}
            >
              {state.words}
            </PickLine>
          )
        })}
      </PickLines>
      {open ? (
        <ListActs
          env={env}
          change={change}
          run={run}
          moves={moves}
          busy={busy}
        />
      ) : null}
      {change.state === 'undone' ? null : (
        <Further
          tables={furtherTables(change, run)}
          picked={picked}
          onPick={onPick}
        />
      )}
      {leftOut.length ? (
        <>
          <ListStrip title="Left out">{leftOut.length}</ListStrip>
          <PickLines label="Models that were left out">
            {leftOut.map((item) => (
              <PickLine
                key={item.model}
                mark={
                  <CircleDashedIcon className="size-3 text-faint" aria-hidden />
                }
                title={tableOf(item.model)}
                when={item.new ? 'New' : 'Changed'}
                picked={picked === item.model}
                onPick={() => onPick(item.model)}
              >
                {item.note || 'Neither tried nor put live'}
              </PickLine>
            ))}
          </PickLines>
          <LeftOutPad env={env} change={change} moves={moves} />
        </>
      ) : null}
    </>
  )
}

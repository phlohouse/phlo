/** The bar at the bottom of every page: what someone started, how far it is, and how it ended. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { ChevronDownIcon, ChevronUpIcon, XIcon } from 'lucide-react'
import { useJobName } from '@/components/pipelines/job-name'
import { Button, buttonVariants } from '@/components/ui/button'
import { ProgressBar } from '@/components/ui/marks'
import { ListStrip, PickLine, PickLines } from '@/components/ui/split'
import { WorkAgain } from '@/components/work/again'
import { WorkDetails } from '@/components/work/details'
import { StepMark } from '@/components/work/steps'
import { StopWork } from '@/components/work/stop'
import { useOpenPaths, useReadAgain } from '@/lib/panes/context'
import {
  closeResults,
  useFollowedWork,
  useSeen,
  wasShown,
} from '@/lib/use-work'
import { useNow } from '@/lib/use-now'
import { cn } from '@/lib/utils'
import { number, sentence } from '@/lib/words'
import { inTheBar, tell, took, whoStarted } from '@/lib/work'
import type { StepState } from '@/lib/data/api/host'
import type { Told } from '@/lib/work'
import type { Env } from '@/lib/data/types'

const washes: Partial<Record<StepState, string>> = {
  running: 'bg-primary-soft',
  worked: 'bg-ok-wash',
  failed: 'bg-bad-wash',
}

const percent = ({ share }: Told) =>
  share === null ? '' : `${Math.floor(share * 100)}%`

/** Reads the pages again once something that went on is over: they may show what it changed. */
function useReadAfter(going: Array<string> | null) {
  const readAgain = useReadAgain()
  const before = React.useRef<Array<string>>([])
  const now = going?.join(' ')
  React.useEffect(() => {
    if (!going) return
    if (before.current.some((id) => !going.includes(id))) void readAgain()
    before.current = going
    // Only when another one goes on.
  }, [now, readAgain])
}

/** What the bar is about now, and whether the open page has told it already. */
function useShown(env: Env) {
  const nameOf = useJobName()
  const { work, away } = useFollowedWork(env)
  const seen = useSeen(env, work?.observed_at)
  const paths = useOpenPaths().map((href) => href.split(/[?#]/)[0])
  useReadAfter(
    work && !away
      ? work.items.filter(({ over }) => !over).map(({ id }) => id)
      : null,
  )
  const items = work ? work.items : []
  const observed = work?.observed_at ?? ''
  const now = useNow(
    observed,
    items.some(({ over }) => !over),
  )
  const about = work && seen ? inTheBar(work, seen) : []
  const shown = about.map((item) => tell(item, now, nameOf))
  const alone = shown.length === 1 ? shown[0] : undefined
  // Its own page has all of it, so the bar goes once that shows how it ended.
  const saidThere =
    alone?.item.over && paths.includes(alone.path) ? alone.item.id : null
  React.useEffect(() => {
    if (saidThere) wasShown(env, saidThere)
  }, [env, saidThere])
  const done = items.filter(
    (item) =>
      item.over && item.mine && !shown.some((one) => one.item.id === item.id),
  )
  return {
    shown: saidThere ? [] : shown,
    done: done.slice(0, 20).map((item) => tell(item, now, nameOf)),
    alone,
    away,
    now: observed,
    here: alone !== undefined && paths.includes(alone.path),
  }
}

/** Of several, what matters most. */
const stateOf = (shown: Array<Told>): StepState =>
  shown.some(({ item }) => !item.over)
    ? 'running'
    : shown.some(({ state }) => state === 'failed')
      ? 'failed'
      : shown[0].state

export function WorkBar({ env }: { env: Env }) {
  const { shown, done, alone, away, now, here } = useShown(env)
  const [open, setOpen] = React.useState(false)
  const [picked, setPicked] = React.useState<string | null>(null)
  const empty = !shown.length
  React.useEffect(() => {
    if (empty) setOpen(false)
  }, [empty])
  if (empty) return null

  const state = stateOf(shown)
  const close = () => {
    closeResults(env, now)
    setOpen(false)
  }
  const pick = (id: string) => {
    setPicked(id)
    setOpen(true)
  }
  return (
    <section
      aria-label="What is going on"
      className={cn(
        '@container/page flex shrink-0 flex-col border-t',
        state === 'failed' ? 'border-bad-line' : 'border-border-strong',
        open && 'h-[min(380px,60dvh)]',
      )}
    >
      <div
        className={cn(
          'flex min-h-10 shrink-0 items-center gap-2.5 px-3 text-[13px]',
          washes[state] ?? 'bg-sunken',
        )}
      >
        <StepMark state={state} />
        {alone ? (
          <One told={alone} away={away} />
        ) : (
          <Several shown={shown} open={open} onPick={pick} />
        )}
        <span className="ml-auto flex shrink-0 items-center gap-1.5">
          {alone ? (
            <Acts
              env={env}
              told={alone}
              away={away}
              here={here}
              onAgain={close}
            />
          ) : null}
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={open ? 'Make it small' : 'Show more of it'}
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? <ChevronDownIcon /> : <ChevronUpIcon />}
          </Button>
          {state === 'running' ? null : (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Close"
              onClick={close}
            >
              <XIcon />
            </Button>
          )}
        </span>
      </div>
      {open ? (
        <div className="flex min-h-0 flex-1 border-t border-line">
          {alone ? (
            <WorkDetails key={alone.item.id} env={env} item={alone.item} />
          ) : (
            <All
              env={env}
              shown={shown}
              done={done}
              picked={picked}
              onPick={setPicked}
            />
          )}
        </div>
      ) : null}
    </section>
  )
}

function One({
  told: { title, about, share },
  away,
}: {
  told: Told
  away: boolean
}) {
  const says = away
    ? 'These pages lost sight of it for a moment. It goes on.'
    : about
  return (
    <>
      <span
        role="status"
        className="min-w-0 truncate font-medium @two/page:shrink-0"
        title={title}
      >
        {title}
      </span>
      <span
        className="hidden min-w-0 flex-1 truncate text-text-3 tabular-nums @two/page:block"
        title={says}
      >
        {says}
      </span>
      {share === null ? null : (
        <span className="mr-2 hidden w-44 shrink-0 sm:block">
          <ProgressBar
            label={`How far it is: ${title}`}
            share={share}
            bad={0}
          />
        </span>
      )}
    </>
  )
}

function Several({
  shown,
  open,
  onPick,
}: {
  shown: Array<Told>
  open: boolean
  onPick: (id: string) => void
}) {
  const going = shown.filter(({ item }) => !item.over)
  return (
    <>
      <span role="status" className="shrink-0 font-medium">
        {going.length
          ? `${number(going.length)} going on`
          : `${number(shown.length)} to look at`}
      </span>
      {open ? (
        <span className="min-w-0 truncate text-text-3">
          {whoStarted(going.map(({ item }) => item))}
        </span>
      ) : (
        <span className="hidden min-w-0 gap-1.5 overflow-hidden sm:flex">
          {shown.slice(0, 4).map((one) => (
            <Button
              key={one.item.id}
              variant="outline"
              size="sm"
              className="min-w-0 shrink bg-card"
              title={one.title}
              onClick={() => onPick(one.item.id)}
            >
              <StepMark state={one.state} />
              <span className="truncate">{one.title}</span>
              <span className="shrink-0 text-text-3 tabular-nums">
                {percent(one)}
              </span>
            </Button>
          ))}
        </span>
      )}
    </>
  )
}

function Acts({
  env,
  told: { item, canStop, path, state },
  here,
  away = false,
  onAgain,
}: {
  env: Env
  told: Told
  /** Its own page is open. */
  here: boolean
  away?: boolean
  onAgain?: () => void
}) {
  return (
    <>
      {canStop && !away ? <StopWork env={env} item={item} size="sm" /> : null}
      {state === 'failed' || state === 'stopped' ? (
        <span className="hidden sm:contents">
          <WorkAgain env={env} item={item} size="sm" onStarted={onAgain} />
        </span>
      ) : null}
      {here ? null : (
        <Link
          to={path}
          search={{ env }}
          className={buttonVariants({ variant: 'outline', size: 'sm' })}
        >
          Open its page
        </Link>
      )}
    </>
  )
}

/** All of them in a list, with what was done lately below, and the picked one beside it. */
function All({
  env,
  shown,
  done,
  picked,
  onPick,
}: {
  env: Env
  shown: Array<Told>
  done: Array<Told>
  picked: string | null
  onPick: (id: string) => void
}) {
  const at =
    [...shown, ...done].find(({ item }) => item.id === picked) ?? shown[0]
  const line = (one: Told) => (
    <PickLine
      key={one.item.id}
      mark={<StepMark state={one.state} />}
      title={one.title}
      when={one.seconds === null ? undefined : sentence(took(one.seconds))}
      picked={one.item.id === at.item.id}
      onPick={() => onPick(one.item.id)}
    >
      {one.about}
    </PickLine>
  )
  return (
    <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 overflow-y-auto @two/page:grid-cols-[minmax(260px,2fr)_minmax(0,5fr)] @two/page:overflow-hidden">
      <div className="@two/page:min-h-0 @two/page:overflow-y-auto">
        <PickLines label="What is going on">{shown.map(line)}</PickLines>
        {done.length ? (
          <>
            <ListStrip title="Done in the last day">
              {number(done.length)}
            </ListStrip>
            <PickLines label="Done in the last day">{done.map(line)}</PickLines>
          </>
        ) : null}
      </div>
      <div className="flex min-w-0 flex-col border-line @max-two/page:border-t @two/page:min-h-0 @two/page:border-l">
        <div className="flex min-h-9 shrink-0 items-center gap-2 border-b border-line px-3 text-[13px]">
          <span className="min-w-0 truncate font-medium">{at.title}</span>
          <span className="ml-auto flex shrink-0 gap-1.5">
            <Acts env={env} told={at} here={false} />
          </span>
        </div>
        <WorkDetails key={at.item.id} env={env} item={at.item} />
      </div>
    </div>
  )
}

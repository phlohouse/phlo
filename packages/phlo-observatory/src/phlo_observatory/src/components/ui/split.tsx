/** A list with what was picked in it beside it. A small screen shows one of the two. */
import * as React from 'react'
import { ArrowDownIcon, ArrowLeftIcon, ArrowUpIcon, XIcon } from 'lucide-react'
import { sized } from '@/lib/sizes'
import { cn } from '@/lib/utils'
import { ActionGroup } from '@/components/ui/action-group'
import { Avatar } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { ResizeLine } from '@/components/ui/resize'
import { RowButton } from '@/components/ui/table'

// `--usual` is the width of the part that keeps its own, until someone drags the line.
const usual = {
  list: '@two/page:[--usual:50%] @5xl/page:[--usual:472px] @7xl/page:[--usual:max(560px,40%)]',
  slim: '@two/page:[--usual:50%] @5xl/page:[--usual:472px] @7xl/page:[--usual:560px]',
  detail: '@two/page:[--usual:420px]',
}

const room = {
  lg: {
    usual: '',
    first: '@two/page:grid-cols-[var(--sized)_0px_minmax(0,1fr)]',
    last: '@two/page:grid-cols-[minmax(0,1fr)_0px_var(--sized)]',
    line: '@two/page:border-r @two/page:border-line',
    shows: '@two/page:flex',
    drags: '@two/page:block -translate-x-[0.5px]',
  },
  xl: {
    usual: '@5xl/page:[--usual:340px] @7xl/page:[--usual:400px]',
    first: '@5xl/page:grid-cols-[var(--sized)_0px_minmax(0,1fr)]',
    last: '@5xl/page:grid-cols-[minmax(0,1fr)_0px_var(--sized)]',
    line: '@5xl/page:border-r @5xl/page:border-line',
    shows: '@5xl/page:flex',
    drags: '@5xl/page:block -translate-x-[0.5px]',
  },
}

/** On a small screen: one of the two at a time, or both below each other. */
const small = {
  one: {
    both: 'grid',
    list: 'min-h-0 overflow-y-auto',
    detail: 'min-h-0 overflow-y-auto',
  },
  stacked: {
    both: 'flex flex-col overflow-y-auto @two/page:grid @two/page:overflow-hidden',
    list: 'shrink-0',
    detail: 'shrink-0 border-line @max-two/page:border-t',
  },
}

/** What was picked, after the line that sets how wide it is. */
function Detail({
  name,
  last,
  drags,
  className,
  children,
}: {
  name: string
  last: boolean
  drags: string
  className: string
  children: React.ReactNode
}) {
  return (
    <>
      <ResizeLine
        name={`split-${name}`}
        label={last ? 'Width of the details' : 'Width of the list'}
        sizes={last ? 'after' : 'before'}
        className={drags}
      />
      <div
        className={cn(
          '@container min-w-0 flex-col @two/page:min-h-0 @two/page:overflow-y-auto',
          className,
        )}
      >
        {children}
      </div>
    </>
  )
}

/** The two panes. Each scrolls by itself, so the list stays where it was. */
export function Split({
  name,
  list,
  detail,
  picked,
  stacks = false,
  side = 'list',
  from = 'lg',
}: {
  /** What the width that someone drags it to is kept under, so each page has its own. */
  name: string
  list: React.ReactNode
  /** Leave it out while there is nothing to show. The list then takes all the room. */
  detail?: React.ReactNode
  /** Someone picked it, so a small screen shows it instead of the list. */
  picked: boolean
  /** The two belong together, so a small screen shows them below each other. */
  stacks?: boolean
  /**
   * Which of the two keeps its width while the other takes the rest. A `slim` list does not
   * grow on a wide screen, for a page with a lot to show beside it.
   */
  side?: 'list' | 'slim' | 'detail'
  /** The width of screen that has room for both. */
  from?: 'lg' | 'xl'
}) {
  const both = room[from]
  const last = side === 'detail'
  const parts = stacks ? small.stacked : small.one
  return (
    <div
      className={cn(
        'min-h-0 flex-1',
        parts.both,
        detail && [usual[side], last ? both.last : both.first],
        last && both.usual,
      )}
      style={sized(`split-${name}`, {
        least: '260px',
        usual: 'var(--usual)',
        most: 'calc(100% - 280px)',
      })}
    >
      <div
        className={cn(
          'min-w-0 flex-col @two/page:min-h-0 @two/page:overflow-y-auto',
          parts.list,
          detail && both.line,
          picked && detail && !stacks ? cn('hidden', both.shows) : 'flex',
        )}
      >
        {list}
      </div>
      {detail ? (
        <Detail
          name={name}
          last={last}
          drags={both.drags}
          className={cn(
            parts.detail,
            picked || stacks ? 'flex' : cn('hidden', both.shows),
          )}
        >
          {detail}
        </Detail>
      ) : null}
    </div>
  )
}

/** What a pane shows, on a page of its own. */
export function Pane({ children }: { children: React.ReactNode }) {
  return (
    <div className="@container flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto">
      {children}
    </div>
  )
}

/** The rows of a list that can be stepped through, and the one that is picked. */
export function usePicked<TRow>(
  rows: ReadonlyArray<TRow>,
  idOf: (row: TRow) => string,
  chosen: string | undefined,
  pick: (id: string) => void,
) {
  const id = chosen ?? (rows[0] === undefined ? undefined : idOf(rows[0]))
  const at = rows.findIndex((row) => idOf(row) === id)
  const step = (by: number) => {
    const next = at < 0 ? undefined : rows[at + by]
    return next === undefined ? undefined : () => pick(idOf(next))
  }
  return {
    id,
    row: at < 0 ? undefined : rows[at],
    previous: step(-1),
    next: step(1),
  }
}

/** Names the part of a list below it, and says how much there is of it. */
export function ListStrip({
  title,
  children,
  level = 2,
}: {
  title: React.ReactNode
  children?: React.ReactNode
  level?: 2 | 3
}) {
  return (
    <div className="flex min-h-6 shrink-0 items-center gap-2 border-b border-line bg-sunken px-3 text-[12.5px] text-muted-foreground not-first:border-t">
      <Heading level={level} size="label" className="mr-auto">
        {title}
      </Heading>
      {children}
    </div>
  )
}

/** The list that holds lines to pick from. */
export function PickLines({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <ul aria-label={label} className="m-0 shrink-0 list-none p-0">
      {children}
    </ul>
  )
}

/** A line of a list that says two things: what it is, and more about it below. */
export function PickLine({
  mark,
  title,
  marks,
  who,
  when,
  picked,
  onPick,
  children,
}: {
  mark: React.ReactNode
  title: string
  /** How it went lately. */
  marks?: React.ReactNode
  /** Who is on it. Null keeps their place in a list where others have someone. */
  who?: { name: string; initials: string; you: boolean } | null
  when?: React.ReactNode
  picked: boolean
  onPick: () => void
  children?: React.ReactNode
}) {
  return (
    <li
      className={cn(
        'relative grid grid-cols-[14px_minmax(0,1fr)] gap-x-2 border-b border-line-soft px-3 py-1.5 text-[13px]',
        picked ? pickedClass : 'hover:bg-soft',
      )}
    >
      <span className="flex h-5 items-center">{mark}</span>
      <span className="flex min-w-0 items-center gap-3">
        <RowButton
          onClick={onPick}
          aria-current={picked ? 'true' : undefined}
          className="min-w-0 flex-1 font-medium"
          title={title}
        >
          {title}
        </RowButton>
        {marks}
        {who ? (
          <Avatar
            initials={who.initials}
            tone={who.you ? 'dark' : 'teal'}
            title={`${who.name} ${who.you ? 'are' : 'is'} on it`}
          />
        ) : who === null ? (
          <span className="size-5 shrink-0" />
        ) : null}
        {when ? (
          <span className="min-w-12 shrink-0 text-right text-[12.5px] text-muted-foreground tabular-nums">
            {when}
          </span>
        ) : null}
      </span>
      {children ? (
        <span className="col-start-2 truncate text-[12.5px] text-muted-foreground">
          {children}
        </span>
      ) : null}
    </li>
  )
}

// On a small screen the list hides what was picked, so nothing is.
const pickedClass =
  '@two/page:bg-primary-soft @two/page:shadow-[inset_2px_0_0_var(--primary)]'

/** The way back on a small screen, for a pane that has no header yet, or never gets one. */
export function BackToList({
  onBack,
  to = 'list',
}: {
  onBack?: () => void
  /** What the small screen shows then. */
  to?: string
}) {
  return onBack ? (
    <Button variant="link" onClick={onBack} className="mb-1.5 @two/page:hidden">
      <ArrowLeftIcon /> Back to the {to}
    </Button>
  ) : null
}

/** Says what the pane is about, with what can be done to it. */
export function PickHeader({
  mark,
  title,
  code = false,
  children,
  previous,
  next,
  onBack,
  backTo,
  actions,
}: {
  mark?: React.ReactNode
  title: React.ReactNode
  code?: boolean
  children?: React.ReactNode
  previous?: () => void
  next?: () => void
  /** Goes back to the list, or to what `backTo` names, on a small screen. */
  onBack?: () => void
  backTo?: string
  actions?: React.ReactNode
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-start gap-x-4 gap-y-2 border-b border-line px-3 py-2">
      <div className="min-w-0 flex-1 basis-[180px]">
        <BackToList onBack={onBack} to={backTo} />
        <Heading level={2} code={code} className="flex items-center gap-2">
          {mark}
          <span className="min-w-0">{title}</span>
        </Heading>
        {children ? (
          <div className="mt-0.5 text-[12.5px] leading-snug text-text-3 [overflow-wrap:anywhere]">
            {children}
          </div>
        ) : null}
      </div>
      <ActionGroup controlsClassName="justify-end gap-1.5">
        {previous || next ? (
          <span className="hidden @two/page:flex">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="The one before"
              disabled={!previous}
              onClick={previous}
            >
              <ArrowUpIcon />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="The next one"
              disabled={!next}
              onClick={next}
            >
              <ArrowDownIcon />
            </Button>
          </span>
        ) : null}
        {actions}
      </ActionGroup>
    </div>
  )
}

/** Gives the room of a pane back to the list. */
export function ClosePane({ onClose }: { onClose: () => void }) {
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label="Close"
      className="hidden @two/page:inline-flex"
      onClick={onClose}
    >
      <XIcon />
    </Button>
  )
}

/** One subject in a pane. Lines keep it apart from the others. */
export function Block({
  title,
  aside,
  flush = false,
  className,
  children,
}: {
  title: React.ReactNode
  aside?: React.ReactNode
  /** What it holds goes from edge to edge, such as a table. */
  flush?: boolean
  className?: string
  children: React.ReactNode
}) {
  const id = React.useId()
  return (
    <section
      aria-labelledby={id}
      className={cn(
        'min-w-0 shrink-0 border-b border-line pt-1.5 text-[13px]',
        !flush && 'pb-2.5',
        className,
      )}
    >
      <div className="flex min-h-6 items-center gap-3 px-3">
        <Heading level={3} size="small" id={id} className="mr-auto">
          {title}
        </Heading>
        {aside ? (
          <span className="flex shrink-0 items-center gap-2 text-[12.5px] text-muted-foreground">
            {aside}
          </span>
        ) : null}
      </div>
      <div className={cn('pt-1', !flush && 'px-3')}>{children}</div>
    </section>
  )
}

/** Subjects in twos next to each other, when the pane is wide enough. */
export function BlockPair({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid shrink-0 grid-cols-1 border-b border-line @xl:grid-cols-2 [&>section]:border-b-0 @max-xl:[&>section+section]:border-t @xl:[&>section:nth-child(even)]:border-l @xl:[&>section:nth-child(n+3)]:border-t">
      {children}
    </div>
  )
}

/** A short list inside a pane: a mark, a name, and what there is to say about it. */
export function Lines({
  label,
  lined = false,
  children,
}: {
  label: string
  /** Rows apart by a line, for a list that fills its pane. */
  lined?: boolean
  children: React.ReactNode
}) {
  return (
    <ul
      aria-label={label}
      className={cn(
        'm-0 list-none p-0 text-[13px]',
        lined && '*:border-b *:border-line-soft *:px-3 *:py-0.5',
      )}
    >
      {children}
    </ul>
  )
}

export function Line({
  mark,
  aside,
  wraps = false,
  children,
}: {
  mark?: React.ReactNode
  aside?: React.ReactNode
  /** It is a sentence, so it is never cut. */
  wraps?: boolean
  children: React.ReactNode
}) {
  return (
    <li
      className={cn(
        'flex break-inside-avoid min-h-6 min-w-0 gap-2 lg:min-h-5',
        wraps ? 'items-baseline' : 'items-center',
      )}
    >
      {mark}
      {/* The name gives way first, down to a readable width. Then the value does. */}
      <span
        className={cn('min-w-32 flex-auto shrink-[999]', !wraps && 'truncate')}
      >
        {children}
      </span>
      {aside ? (
        <span className="min-w-0 truncate text-text-3">{aside}</span>
      ) : null}
    </li>
  )
}

/** Room around text or facts in a list that otherwise goes from edge to edge. */
export function ListPad({ className, ...props }: React.ComponentProps<'div'>) {
  return <div className={cn('shrink-0 px-3 py-2', className)} {...props} />
}

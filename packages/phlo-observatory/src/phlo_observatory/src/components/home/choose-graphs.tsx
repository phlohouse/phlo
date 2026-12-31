/** Chooses the graphs on Home: drag a metric in, move what is there, or take it off. */
import * as React from 'react'
import { useBlocker, useNavigate } from '@tanstack/react-router'
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  GripVerticalIcon,
  PlusIcon,
  XIcon,
} from 'lucide-react'
import {
  getHomeGraphs,
  saveHomeGraphs,
  tryHomeGraph,
} from '@/lib/data/api/home-graphs'
import { getSemanticCatalog } from '@/lib/data/api/semantic'
import {
  graphTitle,
  isDaily,
  moved,
  putAt,
  waysToShow,
} from '@/lib/home-graphs'
import { readAgain, useRead } from '@/lib/use-read'
import { cn } from '@/lib/utils'
import { counted, errorWords } from '@/lib/words'
import { SavedNote } from '@/components/ask/wording'
import {
  DailyGraph,
  DailyGrid,
  SplitGraph,
  splitAside,
} from '@/components/home/graphs'
import { ActionButton } from '@/components/phlo/action-button'
import { PageHeader } from '@/components/phlo/page'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Labelled } from '@/components/ui/field'
import { Input, SearchInput } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import { SideList, SidePanel, SideSection } from '@/components/ui/side'
import { ListPad, ListStrip } from '@/components/ui/split'
import type { SavedWords } from '@/lib/data/api/assistant'
import type {
  HomeGraph,
  HomeGraphView,
  HomeGraphs,
} from '@/lib/data/api/home-graphs'
import type { Env } from '@/lib/data/types'
import type { Placed, Spot, Way } from '@/lib/home-graphs'

const mostGraphs = 24
const DRAGGED = 'application/x-phlo-graph'

/** A graph with the numbers it had when the page opened, which count until it is changed. */
type Item = Placed & { first?: HomeGraphView }

const same = (a: HomeGraph, b: HomeGraph) =>
  JSON.stringify(a) === JSON.stringify(b)

export function ChooseGraphs({ env }: { env: Env }) {
  const now = useRead(
    ['home-graphs', env],
    () => getHomeGraphs({ data: { env } }),
    true,
    { withPage: false },
  )
  if (now.value?.found)
    return <Chooser key={env} env={env} now={now.value.found} />
  return (
    <>
      <PageHeader title="Graphs on Home" />
      <ListPad className="py-2">
        <Ready read={now} lines={8}>
          {() => <Said>You may not see the numbers of these metrics.</Said>}
        </Ready>
      </ListPad>
    </>
  )
}

/** What someone drags, and beside which graph it would land. */
function useDragging(drop: (item: Item, spot: Spot) => void) {
  const [held, setHeld] = React.useState<Item | null>(null)
  const [spot, setSpot] = React.useState<Spot>(null)
  const end = () => {
    setHeld(null)
    setSpot(null)
  }
  return {
    held,
    spot,
    /** On what can be dragged. */
    source: (item: () => Item) => ({
      draggable: true,
      onDragStart: (event: React.DragEvent) => {
        const taken = item()
        event.dataTransfer.setData(DRAGGED, String(taken.id))
        event.dataTransfer.effectAllowed = 'move'
        // Chrome gives up a drag when the page changes while it starts.
        setTimeout(() => setHeld(taken))
      },
      onDragEnd: end,
    }),
    /** On a graph, which something can land before or after. */
    beside: ({ id, graph }: Item) => ({
      onDragOver: (event: React.DragEvent) => {
        if (!held || isDaily(held.graph) !== isDaily(graph)) return
        event.preventDefault()
        event.stopPropagation()
        const box = event.currentTarget.getBoundingClientRect()
        const after = event.clientX > box.left + box.width / 2
        if (spot?.id !== id || spot.after !== after) setSpot({ id, after })
      },
    }),
    /** On the whole page of graphs. Beside none of them, it comes last. */
    target: {
      onDragOver: (event: React.DragEvent) => {
        if (!held) return
        event.preventDefault()
        if (spot) setSpot(null)
      },
      onDrop: (event: React.DragEvent) => {
        if (!held) return
        event.preventDefault()
        drop(held, spot)
        end()
      },
    },
  }
}
type Dragging = ReturnType<typeof useDragging>

/** Saves the choice for everyone, and goes back to Home once it shows there. */
function useSaving(env: Env, revision: string, changed: boolean) {
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [saved, setSaved] = React.useState<SavedWords | null>(null)
  const leaving = React.useRef(false)
  useBlocker({
    shouldBlockFn: () =>
      changed &&
      !leaving.current &&
      !window.confirm('Leave without saving the graphs you chose?'),
    enableBeforeUnload: () => changed && !leaving.current,
  })
  const leave = () => {
    leaving.current = true
    void navigate({ to: '/', search: { env, pick: 'day' } })
  }
  return {
    busy,
    error,
    saved,
    leave,
    save: async (graphs: Array<HomeGraph> | null) => {
      setBusy(true)
      setError(null)
      try {
        const done = await saveHomeGraphs({ data: { env, graphs, revision } })
        await readAgain('home-graphs', env)
        if (done.state === 'live') return leave()
        leaving.current = true
        setSaved(done)
      } catch (reason) {
        setError(errorWords(reason))
      } finally {
        setBusy(false)
      }
    },
  }
}

function Chooser({ env, now: opened }: { env: Env; now: HomeGraphs }) {
  // Someone else's choice must not replace what is being chosen here.
  const [now] = React.useState(opened)
  const [items, setItems] = React.useState<Array<Item>>(() =>
    now.graphs.map((view, id) => ({ id, graph: view.graph, first: view })),
  )
  const next = React.useRef(now.graphs.length)
  const [picked, setPicked] = React.useState<number | null>(null)
  const changed =
    items.length !== now.graphs.length ||
    items.some(({ graph }, at) => !same(graph, now.graphs[at].graph))
  const saving = useSaving(env, now.revision, changed)
  const full = items.length >= mostGraphs
  const put = (item: Item, spot: Spot) => {
    const isNew = !items.some(({ id }) => id === item.id)
    if (isNew && full) return
    setItems(putAt(items, item, spot))
    setPicked(item.id)
  }
  const dragging = useDragging(put)
  const made = ({ graph }: Way): Item => ({ id: next.current++, graph })
  const one = items.find(({ id }) => id === picked)
  return (
    <>
      <PageHeader
        title="Graphs on Home"
        meta="Everyone in the project sees the same ones"
        actions={
          <>
            {now.chosen ? (
              <ActionButton
                operation="v1_home_graphs_save"
                variant="ghost"
                disabled={saving.busy}
                onClick={() => void saving.save(null)}
              >
                Let phlo pick
              </ActionButton>
            ) : null}
            <Button
              variant="outline"
              onClick={() => {
                if (
                  !changed ||
                  saving.saved ||
                  window.confirm('Leave without saving the graphs you chose?')
                )
                  saving.leave()
              }}
            >
              {saving.saved ? 'Back to Home' : 'Cancel'}
            </Button>
            <ActionButton
              operation="v1_home_graphs_save"
              disabled={saving.busy || !changed || saving.saved !== null}
              onClick={() => void saving.save(items.map(({ graph }) => graph))}
            >
              {saving.busy ? 'Saving…' : 'Save'}
            </ActionButton>
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-auto @two/page:flex-row @two/page:overflow-hidden">
        <WhatToShow
          env={env}
          full={full}
          dragging={dragging}
          onTake={made}
          onAdd={(way) => put(made(way), null)}
        />
        <OnHome
          items={items}
          dragging={dragging}
          note={
            saving.error || saving.saved ? (
              <ListPad className="border-b border-line py-2">
                <SavedNote saving={saving} />
              </ListPad>
            ) : null
          }
          tile={(item) => (
            <Tile
              key={item.id}
              env={env}
              item={item}
              today={now.today}
              dragging={dragging}
              picked={item.id === picked}
              onPick={() => setPicked(item.id === picked ? null : item.id)}
              onRemove={() =>
                setItems(items.filter(({ id }) => id !== item.id))
              }
            />
          )}
        />
        {one ? (
          <SidePanel name="home-graph" usual={260} aria-label="This graph">
            <Choices
              key={one.id}
              env={env}
              item={one}
              onChange={(graph) =>
                setItems(
                  items.map((item) =>
                    item.id === one.id ? { ...item, graph } : item,
                  ),
                )
              }
              earlier={moved(items, one.id, -1)}
              later={moved(items, one.id, 1)}
              onMove={setItems}
            />
          </SidePanel>
        ) : null}
      </div>
    </>
  )
}

/** The graphs as Home shows them, where others can be dropped. */
function OnHome({
  items,
  dragging,
  note,
  tile,
}: {
  items: Array<Item>
  dragging: Dragging
  note: React.ReactNode
  tile: (item: Item) => React.ReactNode
}) {
  const daily = items.filter(({ graph }) => isDaily(graph))
  const splits = items.filter(({ graph }) => !isDaily(graph))
  const { held } = dragging
  const lands = (inDaily: boolean) =>
    held !== null && isDaily(held.graph) === inDaily && !dragging.spot
  return (
    <section
      aria-label="On Home"
      className="@container flex min-w-0 shrink-0 flex-col @two/page:min-h-0 @two/page:flex-1 @two/page:shrink @two/page:overflow-auto"
      {...dragging.target}
    >
      {note}
      <ListStrip title="By day">{daily.length}</ListStrip>
      {daily.length ? (
        <DailyGrid count={daily.length}>{daily.map(tile)}</DailyGrid>
      ) : null}
      <Landing shown={lands(true) || !daily.length} active={lands(true)}>
        {daily.length
          ? 'Drop it here to put it last'
          : 'Drag a metric’s “Each day” here'}
      </Landing>
      <ListStrip title="Split up">{splits.length}</ListStrip>
      {splits.length ? (
        <div className="grid shrink-0 grid-cols-1 @xl:grid-cols-2 *:min-w-0 *:border-b *:border-line *:px-3 *:py-2 @xl:*:odd:border-r">
          {splits.map(tile)}
        </div>
      ) : null}
      <Landing shown={lands(false) || !splits.length} active={lands(false)}>
        {splits.length
          ? 'Drop it here to put it last'
          : 'Drag a way to split a metric here'}
      </Landing>
    </section>
  )
}

/** Where something lands that is dropped beside no graph, or what to do while there is none. */
const Landing = ({
  shown,
  active,
  children,
}: {
  shown: boolean
  active: boolean
  children: React.ReactNode
}) =>
  shown ? (
    <div
      className={cn(
        'm-3 shrink-0 rounded-lg border border-dashed px-3 py-4 text-center text-[13px]',
        active
          ? 'border-primary bg-primary-soft text-primary-ink'
          : 'border-line text-muted-foreground',
      )}
    >
      {children}
    </div>
  ) : null

/** Every metric, with each way that Home can show it. */
function WhatToShow({
  env,
  full,
  dragging,
  onTake,
  onAdd,
}: {
  env: Env
  full: boolean
  dragging: Dragging
  onTake: (way: Way) => Item
  onAdd: (way: Way) => void
}) {
  const [query, setQuery] = React.useState('')
  const read = useRead(['semantic-catalog', env], () =>
    getSemanticCatalog({ data: { env } }),
  )
  return (
    <SideList
      name="home-graphs"
      usual={280}
      aria-label="What you can show"
      className="flex flex-col p-0"
    >
      <ListPad className="border-b border-line py-1.5">
        <SearchInput
          aria-label="Find a metric"
          placeholder="Find a metric"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </ListPad>
      <Said className="px-3 py-2">
        {full
          ? `Home has room for ${counted(mostGraphs, 'graph')}. Take one off first.`
          : 'Drag one onto Home, or press its plus.'}
      </Said>
      <Ready read={read} lines={8}>
        {(catalog) => {
          const found = waysToShow(catalog).filter(({ name, label }) =>
            `${name} ${label}`.toLowerCase().includes(query.toLowerCase()),
          )
          if (!found.length)
            return (
              <Said className="px-3">
                {query
                  ? 'No metric has that in its name.'
                  : 'There is no metric to show yet.'}
              </Said>
            )
          return found.map(({ name, label, ways }) => (
            <React.Fragment key={name}>
              <div
                title={name}
                className="truncate border-y border-line-soft bg-soft px-3 py-1 text-[13px]"
              >
                {label}
              </div>
              <ul aria-label={label} className="m-0 list-none p-0">
                {ways.map((way) => (
                  <li
                    key={way.label}
                    className={cn(
                      'flex items-center gap-1.5 py-0.5 pr-2 pl-2 text-[13px] hover:bg-soft',
                      !full && 'cursor-grab',
                    )}
                    {...(full ? {} : dragging.source(() => onTake(way)))}
                  >
                    <GripVerticalIcon
                      aria-hidden
                      className="size-3.5 shrink-0 text-faint"
                    />
                    <span className="min-w-0 flex-1 truncate">{way.label}</span>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      disabled={full}
                      aria-label={`Add ${label}, ${way.label.toLowerCase()}`}
                      onClick={() => onAdd(way)}
                    >
                      <PlusIcon />
                    </Button>
                  </li>
                ))}
              </ul>
            </React.Fragment>
          ))
        }}
      </Ready>
    </SideList>
  )
}

/** The numbers of a graph as it is chosen now. Another title leaves them as they are. */
function useNumbers(env: Env, { graph, first }: Item) {
  const asked = { ...graph, title: null }
  const known =
    first && same({ ...first.graph, title: null }, asked) ? first : null
  const read = useRead(
    ['home-graph', env, JSON.stringify(asked)],
    () => tryHomeGraph({ data: { env, graph: asked } }),
    known === null,
    { withPage: false },
  )
  const value = known ?? read.value
  return {
    ...(known ? { error: null, pending: false, failing: false } : read),
    value: value && { ...value, graph },
  }
}

function Tile({
  env,
  item,
  today,
  dragging,
  picked,
  onPick,
  onRemove,
}: {
  env: Env
  item: Item
  today: string
  dragging: Dragging
  picked: boolean
  onPick: () => void
  onRemove: () => void
}) {
  const read = useNumbers(env, item)
  const title = read.value
    ? graphTitle(read.value)
    : (item.graph.title ?? item.graph.metric)
  const { held, spot } = dragging
  const near = held && held.id !== item.id && spot?.id === item.id
  return (
    <div
      className={cn(
        'relative cursor-grab',
        picked && 'bg-primary-soft',
        held?.id === item.id && 'opacity-40',
      )}
      {...dragging.source(() => item)}
      {...dragging.beside(item)}
    >
      {near ? (
        <span
          aria-hidden
          className={cn(
            'absolute inset-y-0 z-10 w-0.5 bg-primary',
            spot.after ? 'right-0' : 'left-0',
          )}
        />
      ) : null}
      <div className="mb-1 flex items-center gap-1">
        <GripVerticalIcon
          aria-hidden
          className="-ml-1 size-3.5 shrink-0 text-faint"
        />
        <Button
          variant="link"
          aria-pressed={picked}
          onClick={onPick}
          title={`Change ${title}`}
          className="min-w-0 flex-1 justify-start px-0 text-[13px] font-medium text-foreground hover:text-link @two/page:px-0"
        >
          <span className="truncate">{title}</span>
        </Button>
        {read.value && !isDaily(item.graph) ? (
          <span className="shrink-0 text-[12.5px] text-muted-foreground">
            {splitAside(read.value)}
          </span>
        ) : null}
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Take ${title} off Home`}
          title="Take it off Home"
          onClick={onRemove}
        >
          <XIcon />
        </Button>
      </div>
      <Ready read={read} lines={3}>
        {(view) =>
          isDaily(view.graph) ? (
            <DailyGraph view={view} today={today} titled={false} />
          ) : (
            <SplitGraph view={view} />
          )
        }
      </Ready>
    </div>
  )
}

const options = (
  usual: string,
  values: Array<number>,
  now: number | null,
  words: (value: number) => string,
) => [
  { value: '', label: usual },
  ...[...new Set([...values, ...(now === null ? [] : [now])])]
    .sort((a, b) => a - b)
    .map((value) => ({ value: String(value), label: words(value) })),
]
const chosen = (value: string) => (value ? Number(value) : null)

/** How one graph shows its metric. */
function Choices({
  env,
  item,
  onChange,
  earlier,
  later,
  onMove,
}: {
  env: Env
  item: Item
  onChange: (graph: HomeGraph) => void
  /** The graphs with this one a place earlier. Null when it is the first. */
  earlier: Array<Item> | null
  later: Array<Item> | null
  onMove: (items: Array<Item>) => void
}) {
  const { graph } = item
  const { value: view } = useNumbers(env, item)
  const [title, setTitle] = React.useState(graph.title ?? '')
  const daily = isDaily(graph)
  const change = (part: Partial<HomeGraph>) => onChange({ ...graph, ...part })
  const named = () => {
    const said = title.trim() || null
    if (said !== graph.title) change({ title: said })
  }
  const days = (value: number) => `Last ${counted(value, 'day')}`
  return (
    <SideSection title="This graph">
      <Labelled label="Title">
        <Input
          maxLength={80}
          value={title}
          placeholder={
            view
              ? graphTitle({ ...view, graph: { ...graph, title: null } })
              : undefined
          }
          onChange={(event) => setTitle(event.target.value)}
          onBlur={named}
          onKeyDown={(event) => {
            if (event.key === 'Enter') named()
          }}
        />
      </Labelled>
      <Labelled label="Days">
        <Select
          aria-label="Days"
          value={graph.days ? String(graph.days) : ''}
          onValueChange={(value) => change({ days: chosen(value) })}
          options={
            daily
              ? options(
                  'Last 28 days, as usual',
                  [7, 14, 60, 90],
                  graph.days,
                  days,
                )
              : options(
                  'Last 7 days, as usual',
                  [1, 14, 28, 90, 365],
                  graph.days,
                  days,
                )
          }
        />
      </Labelled>
      {daily ? null : (
        <>
          <Labelled label="Order">
            <Select
              aria-label="Order"
              value={graph.order ?? ''}
              onValueChange={(order) => change({ order: order || null })}
              options={[
                { value: '', label: 'As it fits the values' },
                { value: 'largest', label: 'Largest first' },
                { value: 'smallest', label: 'Smallest first' },
                { value: 'name', label: 'By name or number' },
              ]}
            />
          </Labelled>
          <Labelled label="How many">
            <Select
              aria-label="How many"
              value={graph.most ? String(graph.most) : ''}
              onValueChange={(value) => change({ most: chosen(value) })}
              options={options(
                'As it fits the order',
                [3, 5, 10, 20, 50],
                graph.most,
                (value) => `At most ${value}`,
              )}
            />
          </Labelled>
          {view?.adds_up || graph.share ? (
            <CheckLine
              checked={graph.share}
              onCheckedChange={(share) => change({ share })}
            >
              As a percentage of the whole
            </CheckLine>
          ) : null}
        </>
      )}
      <div className="flex gap-1.5">
        <Button
          variant="outline"
          disabled={!earlier}
          onClick={() => earlier && onMove(earlier)}
        >
          <ArrowLeftIcon /> Earlier
        </Button>
        <Button
          variant="outline"
          disabled={!later}
          onClick={() => later && onMove(later)}
        >
          Later <ArrowRightIcon />
        </Button>
      </div>
    </SideSection>
  )
}

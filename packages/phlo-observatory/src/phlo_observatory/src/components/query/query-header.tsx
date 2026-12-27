/** The top of the Query page: the open queries, and what can be done with the one in front. */
import * as React from 'react'
import { getRouteApi } from '@tanstack/react-router'
import { EllipsisIcon, PlayIcon, PlusIcon, SquareIcon } from 'lucide-react'
import { nextQueryTabFocus } from '@/lib/query-workspace'
import { isRunning } from '@/components/query/use-queries'
import { useActionPermission } from '@/components/phlo/action-availability'
import { ActionButton } from '@/components/phlo/action-button'
import { ActionGroup } from '@/components/ui/action-group'
import { Button, buttonVariants } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/menu'
import { cn } from '@/lib/utils'
import type { Queries } from '@/components/query/use-queries'

const appRoute = getRouteApi('/_app')

function Tabs({ queries }: { queries: Queries }) {
  const { tabs, tab, select, addNew } = queries
  const refs = React.useRef<Array<HTMLElement | null>>([])
  React.useEffect(() => {
    refs.current[tabs.findIndex((item) => item.id === tab.id)]?.scrollIntoView({
      block: 'nearest',
      inline: 'nearest',
    })
  }, [tab.id, tabs])
  const move = (event: React.KeyboardEvent, index: number) => {
    const target = nextQueryTabFocus(event.key, tabs.length, index)
    const next = target === index ? undefined : tabs.at(target)
    if (!next || target < 0) return
    event.preventDefault()
    select(next.id)
    refs.current[target]?.focus()
  }
  return (
    <div className="order-last flex w-full min-w-0 items-center gap-1 @two/page:order-none @two/page:w-auto @two/page:flex-1">
      <div
        role="tablist"
        aria-label="Open queries"
        className="flex min-w-0 gap-1 overflow-x-auto [scrollbar-width:none]"
      >
        {tabs.map((item, index) => (
          <Button
            variant="tab"
            key={item.id}
            ref={(element) => {
              refs.current[index] = element
            }}
            id={`query-tab-${item.id}`}
            role="tab"
            aria-controls={`query-panel-${item.id}`}
            aria-selected={item.id === tab.id}
            tabIndex={item.id === tab.id ? 0 : -1}
            title={savedAs(item)}
            onKeyDown={(event) => move(event, index)}
            onClick={() => select(item.id)}
          >
            <span className="max-w-52 truncate">{item.name}</span>
            {item.dirty ? (
              <span aria-label="Has changes that are not saved">•</span>
            ) : null}
          </Button>
        ))}
      </div>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="New query"
        title="New query"
        onClick={addNew}
      >
        <PlusIcon />
      </Button>
    </div>
  )
}

function savedAs({ saved }: Queries['tab']) {
  if (!saved) return 'Not saved'
  return saved.scope === 'user' ? 'Saved for you' : 'Saved for everyone here'
}

/** Shares the saved query in front, or takes it back from everyone. */
function Share({ queries, disabled }: { queries: Queries; disabled: boolean }) {
  const { me } = appRoute.useLoaderData()
  const { saving, share } = queries
  const saved = queries.tab.saved
  if (!saved || !saving.personal || !saving.canShare) return null
  if (saved.scope === 'user')
    return (
      <DropdownMenuItem
        disabled={disabled}
        onClick={() => void share('workspace')}
      >
        Share it with the workspace
      </DropdownMenuItem>
    )
  if (saved.owner !== me.subject) return null
  return (
    <DropdownMenuItem disabled={disabled} onClick={() => void share('user')}>
      Keep it to yourself
    </DropdownMenuItem>
  )
}

/** Opens one of the dialogs for the query in front. */
type Ask = (dialog: 'rename' | 'copy' | 'delete' | 'pin') => void

/** What can be done with the query in front as a saved one. */
function Keeping({ queries, onAsk }: { queries: Queries; onAsk: Ask }) {
  const { tab, isPending, canChange } = queries
  const remove = useActionPermission('v1_saved_query_delete')
  const update = useActionPermission('v1_saved_query_update')
  const create = useActionPermission('v1_saved_query_create')
  if (!tab.saved)
    return (
      <DropdownMenuItem disabled={isPending} onClick={() => onAsk('rename')}>
        Rename it
      </DropdownMenuItem>
    )
  return (
    <>
      <DropdownMenuItem
        disabled={isPending || !update.allowed || !canChange}
        onClick={() => onAsk('rename')}
      >
        Rename it
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={isPending || !create.allowed || !tab.sql.trim()}
        onClick={() => onAsk('copy')}
      >
        Save it as a new query
      </DropdownMenuItem>
      <Share queries={queries} disabled={isPending || !update.allowed} />
      <DropdownMenuItem
        disabled={isPending || !remove.allowed || !canChange}
        onClick={() => onAsk('delete')}
      >
        Delete this saved query
      </DropdownMenuItem>
    </>
  )
}

/** What else can be done with the query in front. */
function More({
  queries,
  canExplain,
  onAsk,
}: {
  queries: Queries
  canExplain: boolean
  onAsk: Ask
}) {
  const { tab, isPending } = queries
  const explain = useActionPermission('v1_query_explain')
  const running = isRunning(tab)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="More for this query"
        className={buttonVariants({ variant: 'ghost', size: 'icon' })}
      >
        <EllipsisIcon />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem
          disabled={running || isPending || !canExplain || !explain.allowed}
          onClick={() => queries.show('plan')}
        >
          Show how it is worked out
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={
            !tab.session?.result ||
            !tab.session.evidence_available ||
            tab.mode === 'plan'
          }
          onClick={() => onAsk('pin')}
        >
          Keep the answer with an incident
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <Keeping queries={queries} onAsk={onAsk} />
        <DropdownMenuItem onClick={queries.close}>Close it</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function QueryHeader({
  queries,
  tables,
  canExplain,
  onSave,
  onAsk,
}: {
  queries: Queries
  /** The list of tables, for a small screen. */
  tables: React.ReactNode
  /** Whether the query engine can say how it would answer. */
  canExplain: boolean
  onSave: () => void
  onAsk: Ask
}) {
  const { tab, isPending } = queries
  const [listOpen, setListOpen] = React.useState(false)
  const running = isRunning(tab)
  React.useEffect(() => setListOpen(false), [tab.id])
  return (
    <header className="flex min-h-[42px] shrink-0 flex-wrap items-center gap-x-2.5 gap-y-2 border-b border-line px-3 py-2 @two/page:flex-nowrap @two/page:py-0">
      <Heading level={1} className="mr-2">
        Query
      </Heading>
      <Tabs queries={queries} />
      <ActionGroup
        className="ml-auto shrink-0"
        controlsClassName="@two/page:justify-end"
      >
        <Popover open={listOpen} onOpenChange={setListOpen}>
          <PopoverTrigger
            className={cn(
              buttonVariants({ variant: 'outline' }),
              '@two/page:hidden',
            )}
          >
            Tables
          </PopoverTrigger>
          <PopoverContent className="max-h-[70dvh] w-[320px] overflow-y-auto p-2.5">
            {tables}
          </PopoverContent>
        </Popover>
        <More queries={queries} canExplain={canExplain} onAsk={onAsk} />
        <ActionButton
          operation={
            tab.saved && queries.canChange
              ? 'v1_saved_query_update'
              : 'v1_saved_query_create'
          }
          variant="outline"
          onClick={onSave}
          disabled={isPending || !tab.sql.trim()}
        >
          Save
        </ActionButton>
        {running ? (
          <ActionButton
            operation="v1_query_cancel"
            variant="outline"
            onClick={() => void queries.stop()}
            disabled={tab.session?.status === 'cancelling'}
          >
            <SquareIcon /> Stop
          </ActionButton>
        ) : (
          <ActionButton
            operation="v1_query_submit"
            data-check="query-run"
            title="Ctrl or ⌘ and Enter"
            onClick={() => void queries.run()}
            disabled={isPending || !tab.sql.trim()}
          >
            <PlayIcon className="fill-current" /> Run
          </ActionButton>
        )}
      </ActionGroup>
    </header>
  )
}

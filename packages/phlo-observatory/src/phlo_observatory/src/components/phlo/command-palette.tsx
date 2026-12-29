/** Provides keyboard-driven navigation through the Observatory command palette. */
import * as React from 'react'
import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { useNavigate, useRouter } from '@tanstack/react-router'
import {
  CodeIcon,
  CornerDownLeftIcon,
  DatabaseIcon,
  ExternalLinkIcon,
  FileOutputIcon,
  FileWarningIcon,
  GitBranchIcon,
  NotebookIcon,
  PlusIcon,
  SearchIcon,
  SparklesIcon,
  WorkflowIcon,
} from 'lucide-react'
import { getAllTables } from '@/lib/data/api/tables'
import { getNotebookPaths } from '@/lib/data/api/notebooks'
import { getSavedQueries } from '@/lib/data/api/query'
import { getPipelineList } from '@/lib/data/api/pipelines'
import { getIncidentList } from '@/lib/data/api/incidents'
import { useAssistant } from '@/components/ask/assistant'
import { NO_DOMAIN } from '@/lib/domains'
import { cn } from '@/lib/utils'
import { Kbd } from '@/components/ui/separator'
import { Said } from '@/components/ui/notice'
import { Button } from '@/components/ui/button'
import { BareInput } from '@/components/ui/input'
import { usePanes } from '@/lib/panes/context'
import { shutWords } from '@/lib/web-pages'
import { useActionPermission } from './action-availability'
import { pageKey } from './nav-items'
import type { NavigateOptions } from '@tanstack/react-router'
import type { NavArea } from './nav-items'
import type { Env } from '@/lib/data/types'
import type { WebPage } from '@/lib/web-pages'

type Cmd = {
  id: string
  group:
    | 'Tables'
    | 'Exported files'
    | 'Jobs'
    | 'Incidents'
    | 'Saved queries'
    | 'Notebooks'
    | 'Actions'
    | 'Pages'
    | 'Tools'
  label: string
  mono?: boolean
  hint?: string
  /** Its domains, which a search finds as well. */
  domains?: Array<string>
  icon: React.ReactNode
  run: (nav: (to: NavigateOptions) => void) => void
  /** The address of another tool, which gets a tab of its own unless it goes beside a page. */
  outside?: string
  /** It has no page of Observatory to put beside another. */
  alone?: boolean
}

const PaletteContext = React.createContext<{
  open: boolean
  setOpen: (o: boolean) => void
  /** Asks for a page to open beside the one that is there. */
  askBeside: () => void
}>({
  open: false,
  setOpen: () => {},
  askBeside: () => {},
})

export const useCommandPalette = () => React.useContext(PaletteContext)

export function CommandPaletteProvider({
  env,
  menu,
  tools = [],
  children,
}: {
  env: Env
  menu: Array<NavArea>
  /** The other tools that have a web page. */
  tools?: Array<WebPage>
  children: React.ReactNode
}) {
  const [open, setOpen] = React.useState(false)
  const [beside, setBeside] = React.useState(false)
  const askBeside = React.useCallback(() => {
    setBeside(true)
    setOpen(true)
  }, [])
  const change = (next: boolean) => {
    if (next) setBeside(false)
    setOpen(next)
  }
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setBeside(false)
        setOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <PaletteContext.Provider value={{ open, setOpen: change, askBeside }}>
      {children}
      <CommandPalette
        key={env}
        env={env}
        menu={menu}
        tools={tools}
        open={open}
        beside={beside}
        onOpenChange={setOpen}
      />
    </PaletteContext.Provider>
  )
}

const iconCls =
  'inline-flex size-6 shrink-0 items-center justify-center rounded-md'

function buildCommands(
  env: Env,
  menu: Array<NavArea>,
  canBranch: boolean,
  canSetUp: boolean,
  canAsk: boolean,
): Array<Cmd> {
  const actions: Array<Cmd> = [
    {
      id: 'new-incident',
      group: 'Actions',
      label: 'New incident',
      hint: 'Review before creating',
      icon: <PlusIcon className="size-4" />,
      run: (nav) =>
        nav({ to: '/incidents', search: { env, dialog: 'new-incident' } }),
    },
  ]
  if (canBranch)
    actions.push({
      id: 'new-branch',
      group: 'Actions',
      label: 'New branch',
      hint: 'Choose a starting ref',
      icon: <GitBranchIcon className="size-4" />,
      run: (nav) =>
        nav({ to: '/branches', search: { env, dialog: 'new-branch' } }),
    })
  if (canSetUp)
    actions.push({
      id: 'ask-phlo',
      group: 'Actions',
      label: 'Set up Ask phlo, the AI helper',
      hint: 'Choose a model',
      icon: <SparklesIcon className="size-4" />,
      run: (nav) =>
        nav({
          to: '/settings',
          search: { env, show: 'assistant', setup: 'use' },
        }),
    })
  if (canAsk)
    actions.push({
      id: 'page:/ask',
      group: 'Pages',
      label: 'Ask phlo',
      hint: 'The chat as a whole page',
      icon: icon(SparklesIcon),
      run: (nav) => nav({ to: '/ask', search: { env } }),
    })
  return [
    ...actions,
    ...menu.flatMap((area) =>
      area.pages.map((page): Cmd => ({
        id: pageKey(page),
        group: 'Pages',
        label: page.label,
        hint: area.pages.length > 1 ? area.label : undefined,
        icon: (
          <span className={cn(iconCls, 'bg-soft text-muted-foreground')}>
            <area.Icon className="size-3.5" />
          </span>
        ),
        run: (nav) =>
          nav({
            to: page.to,
            params: page.extension ? { name: page.extension } : undefined,
            search: { env },
          }),
      })),
    ),
  ]
}

const icon = (Icon: typeof CodeIcon) => (
  <span className={cn(iconCls, 'bg-soft text-muted-foreground')}>
    <Icon className="size-3.5" />
  </span>
)

const inDomains = (names: Array<string>) => {
  const domains = names.filter((name) => name !== NO_DOMAIN)
  return { domains, hint: domains.join(', ') || undefined }
}

const canGoBeside = ({ group, alone }: Cmd) => group !== 'Actions' && !alone

/** One that is down leads to where someone can start it. */
function openTool(env: Env, tool: WebPage): Cmd {
  const { service, title, address, shut } = tool
  return {
    id: `tool:${service}`,
    group: 'Tools',
    label: `Open ${title}`,
    hint: shutWords(tool) ?? 'In a new tab',
    icon: icon(ExternalLinkIcon),
    ...(shut || !address
      ? {
          run: (nav) =>
            nav({ to: '/services', search: { env, pick: service } }),
        }
      : {
          outside: address,
          alone: !tool.inside,
          run: (nav) =>
            nav({ to: '/open/$service', params: { service }, search: { env } }),
        }),
  }
}

/** The saved queries and notebooks, where the project has pages for them. */
function useWork(env: Env, menu: Array<NavArea>, open: boolean) {
  const pages = menu.flatMap((area) => area.pages.map((page) => page.to))
  const queries = pages.includes('/query')
  const notebooks = pages.includes('/notebooks')
  const [work, setWork] = React.useState<Array<Cmd>>([])
  const [missing, setMissing] = React.useState<Array<string>>([])
  React.useEffect(() => {
    if (!open) return
    let stopped = false
    const find = async (what: string, ask: () => Promise<Array<Cmd>>) => {
      try {
        const found = await ask()
        if (!stopped) setWork((before) => [...before, ...found])
      } catch {
        if (!stopped) setMissing((before) => [...before, what])
      }
    }
    setWork([])
    setMissing([])
    if (queries)
      void find('Saved queries', async () =>
        (await getSavedQueries({ data: { env } })).map(
          ({ id, name, scope }) => ({
            id: `query:${id}`,
            group: 'Saved queries',
            label: name,
            hint: scope === 'user' ? 'Only you' : undefined,
            icon: icon(CodeIcon),
            run: (nav) => nav({ to: '/query', search: { env, query: id } }),
          }),
        ),
      )
    if (notebooks)
      void find('Notebooks', async () =>
        (await getNotebookPaths({ data: { env } })).map((path) => ({
          id: `notebook:${path}`,
          group: 'Notebooks',
          label: path,
          mono: true,
          icon: icon(NotebookIcon),
          run: (nav) => nav({ to: '/notebooks', search: { env, path } }),
        })),
      )
    return () => {
      stopped = true
    }
  }, [open, env, queries, notebooks])
  // They come one after the other, and each kind stays together.
  return {
    work: work.toSorted((a, b) => b.group.localeCompare(a.group)),
    missing,
  }
}

/** A few of each kind, so that many tables do not hide the one query that is meant. */
const perGroup = 6
function matching(all: Array<Cmd>, typed: string) {
  if (!typed) return all.slice(0, 12)
  const counts = new Map<string, number>()
  const has = (words: string) => words.toLowerCase().includes(typed)
  // Those with the words in their name come before those in a domain of that name.
  const found = [
    ...all.filter(({ label }) => has(label)),
    ...all.filter(({ label, domains }) => !has(label) && domains?.some(has)),
  ]
  const order = [...new Set(all.map(({ group }) => group))]
  found.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group))
  return found.filter(({ group }) => {
    const count = (counts.get(group) ?? 0) + 1
    counts.set(group, count)
    return count <= perGroup
  })
}

function Highlight({ text, q }: { text: string; q: string }) {
  if (!q) return <>{text}</>
  const i = text.toLowerCase().indexOf(q.toLowerCase())
  if (i < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, i)}
      <mark className="bg-transparent font-semibold text-link">
        {text.slice(i, i + q.length)}
      </mark>
      {text.slice(i + q.length)}
    </>
  )
}

function CommandPalette({
  env,
  menu,
  tools,
  open,
  beside,
  onOpenChange,
}: {
  env: Env
  menu: Array<NavArea>
  tools: Array<WebPage>
  open: boolean
  /** Opens what is picked beside the page that is there. */
  beside: boolean
  onOpenChange: (o: boolean) => void
}) {
  const navigate = useNavigate()
  const canBranch = useActionPermission('v1_branch_create').allowed
  const { state: helper, shows: canAsk } = useAssistant()
  const canSetUp = helper?.enabled === false
  const [q, setQ] = React.useState('')
  const [active, setActive] = React.useState(0)
  const [targets, setTargets] = React.useState<Array<Cmd>>([])
  const [targetError, setTargetError] = React.useState<string>()
  React.useEffect(() => {
    setTargets([])
    setTargetError(undefined)
    if (!open) return
    let stopped = false
    void Promise.all([
      getAllTables({ data: { env, sort: 'used' } }),
      getPipelineList({ data: env }),
      getIncidentList({ data: env }),
    ])
      .then(([tables, pipelines, incidents]) => {
        if (stopped) return
        const commands: Array<Cmd> = [
          ...[
            ...tables.filter(({ kind }) => kind === 'table'),
            ...tables.filter(({ kind }) => kind === 'file'),
          ].map((table): Cmd => ({
            id: `table:${table.asset_id}`,
            group: table.kind === 'file' ? 'Exported files' : 'Tables',
            label: table.asset_id,
            mono: true,
            ...inDomains([table.domain]),
            icon: (
              <span className={cn(iconCls, 'bg-soft text-muted-foreground')}>
                {table.kind === 'file' ? (
                  <FileOutputIcon className="size-3.5" />
                ) : (
                  <DatabaseIcon className="size-3.5" />
                )}
              </span>
            ),
            run: (nav) =>
              nav({
                to: '/assets/$assetId',
                params: { assetId: table.asset_id },
                search: { env },
              }),
          })),
          ...pipelines.jobs.map((job): Cmd => ({
            id: `job:${job.id}`,
            group: 'Jobs',
            label: job.name,
            ...inDomains(job.domains),
            icon: (
              <span className={cn(iconCls, 'bg-soft text-muted-foreground')}>
                <WorkflowIcon className="size-3.5" />
              </span>
            ),
            run: (nav) =>
              nav({
                to: '/pipelines/$jobName',
                params: { jobName: job.id },
                search: { env },
              }),
          })),
          ...incidents.incidents
            .filter((item) => item.status !== 'resolved')
            .map((incident): Cmd => ({
              id: `incident:${incident.id}`,
              group: 'Incidents',
              label: incident.title,
              icon: (
                <span className={cn(iconCls, 'bg-soft text-muted-foreground')}>
                  <FileWarningIcon className="size-3.5" />
                </span>
              ),
              run: (nav) =>
                nav({
                  to: '/incidents/$incidentId',
                  params: { incidentId: incident.id },
                  search: { env },
                }),
            })),
        ]
        setTargets(commands)
      })
      .catch((error) => {
        if (!stopped)
          setTargetError(
            error instanceof Error
              ? error.message
              : 'Search targets are unavailable.',
          )
      })
    return () => {
      stopped = true
    }
  }, [open, env])
  const { work, missing } = useWork(env, menu, open)
  const all = React.useMemo(
    () => [
      ...buildCommands(env, menu, canBranch, canSetUp, canAsk),
      ...tools.map((tool) => openTool(env, tool)),
      ...targets,
      ...work,
    ],
    [targets, work, env, menu, tools, canBranch, canSetUp, canAsk],
  )
  const results = React.useMemo(
    () =>
      matching(beside ? all.filter(canGoBeside) : all, q.trim().toLowerCase()),
    [q, all, beside],
  )
  const activeIndex = results.length ? Math.min(active, results.length - 1) : -1

  React.useEffect(() => setActive(0), [q])
  React.useEffect(() => {
    if (activeIndex > 0)
      document
        .getElementById(`command-option-${activeIndex}`)
        ?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex])
  React.useEffect(() => {
    if (!open) setQ('')
  }, [open])

  const router = useRouter()
  const panes = usePanes()
  const runAt = (i: number, next = beside) => {
    const c = results[i]
    if (!c) return
    onOpenChange(false)
    // An action opens a dialog on a page, so it is no page to put beside another.
    if (next && panes && canGoBeside(c))
      c.run((to) => {
        panes.openBeside(router.buildLocation(to).href)
      })
    else if (c.outside) window.open(c.outside, '_blank', 'noopener')
    else c.run((to) => void navigate(to))
  }

  let lastGroup = ''
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Backdrop className="fixed inset-0 z-50 bg-scrim" />
        <DialogPrimitive.Popup
          aria-label="Search or do"
          className="fixed top-[12vh] left-1/2 z-50 flex max-h-[70vh] w-[calc(100vw-2rem)] max-w-[640px] -translate-x-1/2 flex-col overflow-hidden rounded-[14px] bg-card shadow-dialog outline-none"
        >
          <div className="flex items-center gap-2.5 border-b border-line px-4">
            <SearchIcon className="size-4 text-muted-foreground" />
            <BareInput
              role="combobox"
              aria-autocomplete="list"
              aria-expanded={open}
              aria-controls="command-palette-options"
              aria-activedescendant={
                activeIndex >= 0 ? `command-option-${activeIndex}` : undefined
              }
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  setActive((a) => Math.min(a + 1, results.length - 1))
                } else if (e.key === 'ArrowUp') {
                  e.preventDefault()
                  setActive((a) => Math.max(a - 1, 0))
                } else if (e.key === 'Enter') {
                  e.preventDefault()
                  runAt(activeIndex, beside || e.altKey)
                }
              }}
              placeholder={
                beside
                  ? 'Open a page, table, query or notebook beside this one'
                  : 'Search pages, tables, queries and tools'
              }
              aria-label="Search"
              className="h-12 flex-1 text-[15px]"
            />
            <Kbd>esc</Kbd>
          </div>
          {targetError ? (
            <Said className="px-4 py-2">
              Table, job and incident search is unavailable. {targetError} Page
              navigation remains available.
            </Said>
          ) : null}
          {missing.length ? (
            <Said className="px-4 py-2">
              {missing.join(' and ')} can’t be searched now.
            </Said>
          ) : null}
          <div
            id="command-palette-options"
            role="listbox"
            aria-label="Search results"
            className="min-h-0 overflow-y-auto p-1.5"
          >
            {results.length === 0 ? (
              <div className="px-3 py-6 text-center text-[13px] text-muted-foreground">
                Nothing matches "{q}"
              </div>
            ) : null}
            {results.map((c, i) => {
              const header = c.group !== lastGroup ? c.group : null
              lastGroup = c.group
              return (
                <React.Fragment key={c.id}>
                  {header ? (
                    <div className="px-3 pt-2.5 pb-1 text-xs tracking-wide text-muted-foreground">
                      {header}
                    </div>
                  ) : null}
                  <Button
                    variant="item"
                    id={`command-option-${i}`}
                    role="option"
                    aria-selected={i === activeIndex}
                    onMouseEnter={() => setActive(i)}
                    onClick={(e) => runAt(i, beside || e.altKey)}
                    className="min-h-10 gap-3 px-3"
                  >
                    {c.icon}
                    <span
                      className={cn(
                        'min-w-0 flex-1 truncate',
                        c.mono && 'font-mono text-[13px]',
                      )}
                    >
                      <Highlight text={c.label} q={q.trim()} />
                    </span>
                    {c.hint ? (
                      <span className="text-xs text-muted-foreground">
                        {c.hint}
                      </span>
                    ) : null}
                    {i === activeIndex ? (
                      <CornerDownLeftIcon className="size-3.5 text-muted-foreground" />
                    ) : null}
                  </Button>
                </React.Fragment>
              )
            })}
          </div>
          <div className="flex items-center gap-4 border-t border-line bg-raised px-4 py-2 text-xs text-muted-foreground">
            <span className="flex items-center gap-1.5">
              <Kbd>↑</Kbd>
              <Kbd>↓</Kbd> Move
            </span>
            <span className="flex items-center gap-1.5">
              <Kbd>↵</Kbd> {beside ? 'Open beside' : 'Open'}
            </span>
            {beside ? null : (
              <span className="flex items-center gap-1.5 max-lg:hidden">
                <Kbd>⌥ / Alt ↵</Kbd> Open beside
              </span>
            )}
          </div>
        </DialogPrimitive.Popup>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

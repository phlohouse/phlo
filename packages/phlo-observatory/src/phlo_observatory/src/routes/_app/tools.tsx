/** The tools this lakehouse has and can have, and what changes with the one beside the list. */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { ToolPane } from '@/components/host/tool-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { StateMark } from '@/components/ui/marks'
import {
  BackToList,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { getHostJobs } from '@/lib/data/api/host'
import { getToolChange, getTools } from '@/lib/data/api/tools'
import { markOf } from '@/lib/marks'
import { canChange, caution, grouped, state } from '@/lib/tools'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { number } from '@/lib/words'
import type { Tool, ToolsLook } from '@/lib/data/api/tools'

/** In the order of the list, which starts with the first one. */
const inOrder = (look: ToolsLook | null) =>
  grouped(look?.result?.tools ?? []).flatMap(({ rows }) => rows)

export const Route = createFileRoute('/_app/tools')({
  validateSearch: z.object({
    /** The tool beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env, pick: search.pick }),
  loader: async ({ deps: { env, pick } }) => {
    const [look, host] = await Promise.all([
      getTools({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    const tools = inOrder(look)
    const tool = pick ? tools.find(({ name }) => name === pick) : tools.at(0)
    const change =
      tool && canChange(tool)
        ? await getToolChange({
            data: {
              env,
              name: tool.name,
              way: tool.added ? 'remove' : 'add',
            },
          })
        : null
    return { look, host, change }
  },
  head: () => ({ meta: [{ title: 'Tools · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ToolsPage,
})

function ToolsPage() {
  const { look, host, change } = Route.useLoaderData()
  const { env, pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const [busy, setBusy] = React.useState(false)
  const tools = inOrder(look)
  const picking = usePicked(tools, ({ name }) => name, pick, open)
  const looking = look?.looking || change?.looking
  useRefresh(looking ? 2 : 30, look !== null && !busy)
  const added = tools.filter((tool) => tool.added).length
  return (
    <>
      <PageHeader
        title="Tools"
        meta={
          tools.length
            ? `${number(added)} added, ${number(tools.length - added)} more to choose from`
            : undefined
        }
      />
      {look?.result ? (
        <Split
          picked={pick !== undefined}
          list={
            <>
              <ListTop look={look} host={host} busy={busy} />
              <Listing look={look} picked={picking.id} onPick={open} />
            </>
          }
          detail={
            picking.row ? (
              <ToolPane
                key={picking.row.name}
                env={env}
                tool={picking.row}
                change={change}
                helperRuns={look.helper.running}
                onBusy={setBusy}
                previous={picking.previous}
                next={picking.next}
                onBack={back}
              />
            ) : (
              <ListPad>
                <BackToList onBack={back} />
                <EmptyState title="Nothing to show">
                  There is no tool called {pick} here.
                </EmptyState>
              </ListPad>
            )
          }
        />
      ) : (
        <PageBody>
          {look ? (
            <NotSeen what="the tools" look={look} />
          ) : (
            <EmptyState title="Only admins see the tools">
              Ask one of them if you need something that is not here.
            </EmptyState>
          )}
        </PageBody>
      )}
    </>
  )
}

function Listing({
  look,
  picked,
  onPick,
}: {
  look: ToolsLook
  picked: string | undefined
  onPick: (name: string) => void
}) {
  return (
    <>
      {grouped(look.result?.tools ?? []).map(({ key, title, rows }) => (
        <React.Fragment key={key}>
          <ListStrip title={title} />
          <PickLines label={title}>
            {rows.map((tool) => (
              <ToolLine
                key={tool.name}
                tool={tool}
                picked={tool.name === picked}
                onPick={() => onPick(tool.name)}
              />
            ))}
          </PickLines>
        </React.Fragment>
      ))}
    </>
  )
}

function ToolLine({
  tool,
  picked,
  onPick,
}: {
  tool: Tool
  picked: boolean
  onPick: () => void
}) {
  const { words, tone } = state(tool)
  const less = caution(tool)
  return (
    <PickLine
      mark={<StateMark tone={markOf(tone)} />}
      title={tool.title}
      marks={
        less ? (
          <Badge variant="outline" size="sm" title={less.words}>
            {less.label}
          </Badge>
        ) : null
      }
      when={words}
      picked={picked}
      onPick={onPick}
    >
      {tool.does}
    </PickLine>
  )
}

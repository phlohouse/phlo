/** The tools this lakehouse has and can have, and what changes with the one beside the list. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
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
import { CommandLine } from '@/components/activity/command-line'
import { getHostJobs } from '@/lib/data/api/host'
import { getToolChange, getTools } from '@/lib/data/api/tools'
import { markOf } from '@/lib/marks'
import { canChange, caution, grouped, state, tally } from '@/lib/tools'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import type { Tool, ToolsLook } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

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
  const tools = inOrder(look)
  const picking = usePicked(tools, ({ name }) => name, pick, open)
  const looking = look?.looking || change?.looking
  useRefresh(looking ? 2 : 30, look !== null)
  return (
    <>
      <PageHeader
        title="Tools"
        meta={tools.length ? tally(tools) : undefined}
      />
      {look?.result ? (
        <Split
          name="tools"
          picked={pick !== undefined}
          list={
            <>
              <ListTop look={look} host={host} />
              <Listing look={look} picked={picking.id} onPick={open} />
              <Elsewhere env={env} />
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

/** Where to change the parts of phlo that are not on this list. */
function Elsewhere({ env }: { env: Env }) {
  return (
    <ListPad className="border-t border-line text-[13px] text-text-2">
      <p className="m-0">
        Not on this list: storage, the query engine and what runs the pipelines
        belong to the{' '}
        <Link to="/upgrades/move" search={{ env }} className="underline">
          stack
        </Link>
        . Sign-in is under{' '}
        <Link to="/people" search={{ env }} className="underline">
          People and access
        </Link>
        . A vault for passwords comes with a package, and is then under{' '}
        <Link to="/passwords" search={{ env }} className="underline">
          Passwords and keys
        </Link>
        :
      </p>
      <CommandLine command="phlo packages search vault" />
    </ListPad>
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

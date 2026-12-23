/** One tool: what adding or removing it changes, and the button that does it. */
import * as React from 'react'
import { createFileRoute, notFound, useRouter } from '@tanstack/react-router'
import { PageTitle } from '@/components/activity/panel'
import { FromATerminal, HostProgress } from '@/components/host/change-dialog'
import { GoingOn } from '@/components/host/going-on'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { ToolChanges } from '@/components/host/tool-change'
import { OpenTool } from '@/components/host/open-tool'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { getHostJobs } from '@/lib/data/api/host'
import { getToolChange, getTools } from '@/lib/data/api/tools'
import { useTimeZone } from '@/lib/time'
import { caution, obstacle } from '@/lib/tools'
import { useHostJob } from '@/lib/use-host-job'
import { useRefresh } from '@/lib/use-refresh'
import type { Tool, ToolChangeLook, ToolsLook } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/tools/$name')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env }, params: { name } }) => {
    const [look, host] = await Promise.all([
      getTools({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    const tool = look?.result?.tools.find((one) => one.name === name)
    if (look?.result && !tool) throw notFound()
    const change =
      tool && !tool.needs_containers
        ? await getToolChange({
            data: { env, name, way: tool.added ? 'remove' : 'add' },
          })
        : null
    return { look, host, tool, change }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.tool?.title ?? 'Tool'} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  component: ToolPage,
})

type Asked = ReturnType<typeof useHostJob>

function ToolPage() {
  const { look, host, tool, change } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const work = useHostJob(env, () => void router.invalidate())
  const looking = look?.looking || change?.looking
  useRefresh(looking ? 2 : 30, look !== null && !work.busy)
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Lakehouse', to: '/services' },
          { label: 'Tools', to: '/tools' },
        ]}
        title={tool?.title ?? 'Tool'}
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <PageBody className="lg:px-8 lg:py-7">
          {work.busy ? null : <GoingOn jobs={host?.items} />}
          <Body look={look} tool={tool} change={change} work={work} />
        </PageBody>
        {tool && look && !tool.needs_containers && !work.busy ? (
          <Do
            env={env}
            tool={tool}
            change={change}
            work={work}
            helperRuns={look.helper.running}
          />
        ) : null}
      </div>
    </>
  )
}

function Body({
  look,
  tool,
  change,
  work,
}: {
  look: ToolsLook | null
  tool: Tool | undefined
  change: ToolChangeLook | null
  work: Asked
}) {
  const zone = useTimeZone()
  if (!look)
    return (
      <EmptyState title="Only admins add and remove tools">
        Ask one of them if you need something that is not here.
      </EmptyState>
    )
  if (!tool) return <NotSeen what="the tools" look={look} />
  return (
    <>
      <Title tool={tool} />
      <SeenBefore look={look} zone={zone} />
      <Work tool={tool} work={work} />
      {work.busy ? null : <Change tool={tool} change={change} />}
    </>
  )
}

function Title({ tool }: { tool: Tool }) {
  const less = caution(tool)
  return (
    <PageTitle
      title={
        tool.added || tool.needs_containers ? tool.title : `Add ${tool.title}`
      }
    >
      {tool.does}
      {less ? ` ${less.label}: ${less.words}` : ''}
    </PageTitle>
  )
}

/** How the adding or removing goes that was started here. */
function Work({
  tool: { title },
  work: { job, busy, away, error },
}: {
  tool: Tool
  work: Asked
}) {
  const adds = React.useRef(true)
  if (job) adds.current = job.kind === 'tools.add'
  if (error) return <Notice tone="bad">{error}</Notice>
  return busy || job ? (
    <HostProgress
      job={job}
      away={away}
      doing={adds.current ? `Adding ${title}` : `Removing ${title}`}
      done={adds.current ? `${title} is in.` : `${title} is out.`}
    />
  ) : null
}

function Change({
  tool,
  change,
}: {
  tool: Tool
  change: ToolChangeLook | null
}) {
  if (tool.needs_containers)
    return (
      <Notice>
        {tool.title} runs in a container, and this lakehouse runs without them.
        Move it to a pond or a lake to use it.
      </Notice>
    )
  if (!change) return null
  return change.result ? (
    <ToolChanges tool={tool} change={change.result} />
  ) : (
    <NotSeen
      what={`what ${tool.added ? 'removing' : 'adding'} ${tool.title} changes`}
      look={change}
    />
  )
}

/** Where to open the tool, and the button that adds or removes it. */
function Do({
  env,
  tool,
  change,
  work,
  helperRuns,
}: {
  env: Env
  tool: Tool
  change: ToolChangeLook | null
  work: Asked
  helperRuns: boolean
}) {
  const way = tool.added ? 'remove' : 'add'
  const result = change?.result
  return (
    <SidePanel aria-label={`${tool.title} here`} from="xl">
      {tool.added ? <OpenTool tool={tool} env={env} /> : null}
      <SideSection title={tool.added ? 'Remove it' : 'Nothing has changed yet'}>
        <p className="m-0 text-text-2">
          {tool.added
            ? 'It goes at once, for everyone.'
            : 'If it does not start, phlo puts everything back the way it was.'}
        </p>
        <Button
          variant={tool.added ? 'outline' : 'default'}
          disabled={!helperRuns || !result || obstacle(result) !== null}
          onClick={() =>
            void work.ask({
              kind: `tools.${way}`,
              details: { name: tool.name },
            })
          }
        >
          {`${tool.added ? 'Remove' : 'Add'} ${tool.title}`}
        </Button>
        <Said>Only admins can do this. It is recorded in the audit log.</Said>
      </SideSection>
      <FromATerminal
        command={`phlo services ${way} ${tool.name}`}
        helperRuns={helperRuns}
      />
    </SidePanel>
  )
}

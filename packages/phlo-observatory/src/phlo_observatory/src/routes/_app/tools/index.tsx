/** The tools this lakehouse has, and those someone can add to it. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { PageTitle } from '@/components/activity/panel'
import { GoingOn } from '@/components/host/going-on'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Dot } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { Notice } from '@/components/ui/notice'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import { getHostJobs } from '@/lib/data/api/host'
import { getTools } from '@/lib/data/api/tools'
import { useTimeZone } from '@/lib/time'
import { caution, grouped, state } from '@/lib/tools'
import { useRefresh } from '@/lib/use-refresh'
import { counted } from '@/lib/words'
import type { Column } from '@/components/ui/table'
import type { Tool, ToolsLook } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/tools/')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getTools({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host }
  },
  head: () => ({ meta: [{ title: 'Tools · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ToolsPage,
})

function ToolsPage() {
  const { look, host } = Route.useLoaderData()
  const { env } = Route.useSearch()
  useRefresh(look?.looking ? 2 : 30, look !== null)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Lakehouse', to: '/services' }]}
        title="Tools"
      />
      <PageBody className="lg:px-8 lg:py-7">
        <GoingOn jobs={host?.items} />
        <Body look={look} env={env} />
      </PageBody>
    </>
  )
}

function Body({ look, env }: { look: ToolsLook | null; env: Env }) {
  const zone = useTimeZone()
  if (!look)
    return (
      <EmptyState title="Only admins see the tools">
        Ask one of them if you need something that is not here.
      </EmptyState>
    )
  if (!look.result) return <NotSeen what="the tools" look={look} />
  const { tools } = look.result
  const added = tools.filter((tool) => tool.added).length
  return (
    <>
      <PageTitle
        title={
          added
            ? `${counted(added, 'tool')} added, ${tools.length - added} more to choose from`
            : `${counted(tools.length, 'tool')} to choose from`
        }
      >
        A tool runs beside your tables. Open one to see what adding or removing
        it changes, before anything is changed.
      </PageTitle>
      <SeenBefore look={look} zone={zone} />
      {tools.some((tool) => tool.needs_containers) ? (
        <WithoutContainers />
      ) : null}
      <DataTable
        label="Tools"
        groups={grouped(tools)}
        rowKey={(tool) => tool.name}
        columns={columns(env)}
        stacks
      />
    </>
  )
}

function WithoutContainers() {
  return (
    <Notice>
      These tools run in containers, and this lakehouse runs without them. Move
      it to a pond or a lake to use one.
    </Notice>
  )
}

const columns = (env: Env): Array<Column<Tool>> => [
  {
    key: 'title',
    head: 'Tool',
    heads: true,
    width: '240px',
    cell: (tool) => (
      <span className="flex items-center gap-2">
        <Link
          to="/tools/$name"
          params={{ name: tool.name }}
          search={{ env }}
          className={rowLinkClass}
        >
          {tool.title}
        </Link>
        {caution(tool) ? (
          <Badge variant="outline" size="sm" title={caution(tool)?.words}>
            {caution(tool)?.label}
          </Badge>
        ) : null}
      </span>
    ),
  },
  {
    key: 'does',
    head: 'What it is for',
    phone: 'line',
    wrap: true,
    cell: (tool) => tool.does,
  },
  {
    key: 'state',
    head: 'Here',
    width: '130px',
    cell: (tool) => {
      const { words, tone } = state(tool)
      return (
        <span className="flex items-center gap-2">
          <Dot tone={tone} />
          {words}
        </span>
      )
    },
  },
]

/** The reports that someone may open: what each is called, whose it is and how new. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { FileTextIcon, PlusIcon } from 'lucide-react'
import { useDomains } from '@/components/phlo/domain'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { buttonVariants } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { Pane } from '@/components/ui/split'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import { getReports } from '@/lib/data/api/reports'
import { NO_DOMAIN } from '@/lib/domains'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, listed } from '@/lib/words'
import type { ReportList, ReportSummary } from '@/lib/data/api/reports'
import type { Column } from '@/components/ui/table'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/reports/')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps }) => ({
    ...(await getReports({ data: deps })),
    now: new Date().toISOString(),
  }),
  head: () => ({ meta: [{ title: 'Reports · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ReportsPage,
})

const columns = (
  env: Env,
  zone: string,
  now: string,
): Array<Column<ReportSummary>> => [
  {
    key: 'title',
    head: 'Report',
    heads: true,
    width: '38%',
    title: ({ title }) => title,
    cell: ({ name, title }) => (
      <Link
        to="/reports/$name"
        params={{ name }}
        search={{ env }}
        className={rowLinkClass}
      >
        {title}
      </Link>
    ),
  },
  {
    key: 'state',
    head: 'Updated',
    width: '18%',
    title: ({ problem }) => problem ?? undefined,
    cell: ({ built_at: built, problem }) =>
      problem ? (
        <span className="text-bad-text">Its file has a mistake</span>
      ) : built ? (
        moment(built, zone, now)
      ) : (
        <span className="text-muted-foreground">Not built yet</span>
      ),
  },
  {
    key: 'author',
    head: 'Author',
    width: '18%',
    phone: 'hide',
    title: ({ author }) => author ?? undefined,
    cell: ({ author }) =>
      author ?? <span className="text-muted-foreground">Not known</span>,
  },
  {
    key: 'tables',
    head: 'Reads',
    phone: 'hide',
    kind: 'code',
    title: ({ tables }) => tables.join(', '),
    cell: ({ tables }) => (tables.length ? listed(tables) : ''),
  },
]

function ReportsPage() {
  const list = Route.useLoaderData()
  const { env } = Route.useSearch()
  const zone = useTimeZone()
  useRefresh(30)
  const { items, unavailable } = list
  const { groups } = useDomains(items, ({ domain }) => domain ?? NO_DOMAIN, {
    noun: 'report',
  })
  const mayWrite = list.can_write && !unavailable
  return (
    <>
      <PageHeader
        title="Reports"
        meta={items.length ? counted(items.length, 'report') : undefined}
        actions={mayWrite ? <NewReport env={env} /> : null}
      />
      {unavailable && items.length ? (
        <Notice tone="warn" strip className="border-t-0">
          {unavailable}
        </Notice>
      ) : null}
      {items.length ? (
        <Pane>
          <DataTable
            label="Reports"
            fills
            stacks
            columns={columns(env, zone, list.now)}
            groups={groups}
            rowKey={({ name }) => name}
          />
        </Pane>
      ) : (
        <PageBody>
          <None list={list} env={env} />
        </PageBody>
      )}
    </>
  )
}

const NewReport = ({ env }: { env: Env }) => (
  <Link to="/reports/new" search={{ env }} className={buttonVariants()}>
    <PlusIcon /> New report
  </Link>
)

function None({
  list: { unavailable, can_write: canWrite },
  env,
}: {
  list: ReportList
  env: Env
}) {
  const icon = <FileTextIcon className="size-3" />
  if (unavailable)
    return (
      <EmptyState
        icon={icon}
        title="Add Reports to this lakehouse first"
        action={
          <Link
            to="/tools"
            search={{ env, pick: 'reports' }}
            className={buttonVariants({ variant: 'outline' })}
          >
            See it under Tools
          </Link>
        }
      >
        Reports are pages with text, charts and tables that update after your
        tables load, for the people you choose.
      </EmptyState>
    )
  return (
    <EmptyState
      icon={icon}
      title="There is no report for you yet"
      action={canWrite ? <NewReport env={env} /> : null}
    >
      {canWrite
        ? 'Write one here, or run a query and press Make a report below its answer. It updates after its tables load, and only you see it until you share it.'
        : 'A report shows up here when its author shares it with you.'}
    </EmptyState>
  )
}

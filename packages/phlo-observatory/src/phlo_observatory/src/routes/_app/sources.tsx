/** Where the data comes from: what is connected, what was loaded, and how to add more. */
import {
  Link,
  createFileRoute,
  redirect,
  useRouter,
} from '@tanstack/react-router'
import { UploadIcon } from 'lucide-react'
import { z } from 'zod'
import { getSourceKinds, getSources } from '@/lib/data/api/sources'
import { getBranchesPage } from '@/lib/data/api/branches'
import { optionalRead } from '@/lib/data/api/client'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { getWorkbookLayouts } from '@/lib/data/api/workbooks'
import { getLoads } from '@/lib/data/api/loads'
import { LoadsInventory } from '@/components/sources/loads'
import {
  getCsvUploadForNavigation,
  listCsvUploads,
} from '@/lib/data/api/uploads'
import { CsvUploadReview } from '@/components/sources/csv-upload'
import { UploadInventory } from '@/components/sources/upload-history'
import { SourcePane, SourceRows } from '@/components/sources/source-list'
import { WorkbookLayouts } from '@/components/sources/workbook-layouts'
import { SourceKindPicker } from '@/components/sources/source-kinds'
import { Button, buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { useTimeZone } from '@/lib/time'
import { number } from '@/lib/words'
import type { SourceKind } from '@/lib/data/api/sources'

export const Route = createFileRoute('/_app/sources')({
  validateSearch: z.object({
    tab: z
      .enum(['connected', 'add', 'upload', 'loads', 'retained', 'workbooks'])
      .default('connected')
      .catch('connected'),
    archived: z.boolean().optional().catch(undefined),
    upload: z
      .string()
      .regex(/^[a-f0-9]{32}$/)
      .optional()
      .catch(undefined),
    cursor: z.string().optional().catch(undefined),
    /** The source beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({
    env: search.env,
    cursor: search.cursor,
    upload: search.upload,
    tab: search.tab,
    archived: search.archived,
  }),
  loader: async ({ deps }) => {
    // Without branches there is nothing to try a load on: the file becomes a table.
    if (deps.tab === 'upload' && !(await hasBranches(deps.env)))
      throw redirect({
        to: '/file-tables/new',
        search: { env: deps.env, upload: deps.upload },
      })
    return {
      ...(await getSources({ data: { env: deps.env, cursor: deps.cursor } })),
      kinds: await readSourceKinds(),
      loads:
        deps.tab === 'loads'
          ? await getLoads({ data: { env: deps.env } })
          : null,
      layouts:
        deps.tab === 'workbooks'
          ? await optionalRead(getWorkbookLayouts({ data: { env: deps.env } }))
          : null,
      retained:
        deps.tab === 'retained'
          ? await listCsvUploads({
              data: { env: deps.env, include_archived: deps.archived },
            })
          : null,
      upload: deps.upload
        ? await getCsvUploadForNavigation({
            data: { env: deps.env, upload_id: deps.upload },
          }).then((upload) => {
            if (upload === null)
              throw redirect({
                to: '/sources',
                search: { env: deps.env, tab: 'retained', archived: true },
              })
            return upload
          })
        : null,
    }
  },
  head: () => ({ meta: [{ title: 'Sources · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: SourcesPage,
})
async function hasBranches(env: string) {
  const read = await optionalRead(getBranchesPage({ data: { env } }))
  return read.state !== 'available' || read.data.branches.length > 0
}
type Kinds = Awaited<ReturnType<typeof readSourceKinds>>
/** Whether an installed package loads a file this way. */
const offers = (kinds: Kinds, flow: SourceKind['flow']) =>
  kinds.state === 'available' &&
  kinds.data.items.some((kind) => kind.flow === flow)
function readSourceKinds() {
  return optionalRead(getSourceKinds())
}

const views = {
  connected: 'Connected',
  loads: 'Loads',
  retained: 'Files',
  workbooks: 'Excel',
  add: 'Add a source',
}
type View = keyof typeof views
const shownViews: Array<View> = [
  'connected',
  'loads',
  'retained',
  'workbooks',
  'add',
]

function SourcesPage() {
  const { env, items, next_cursor, kinds, upload } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  if (search.tab === 'upload')
    return (
      <>
        <PageHeader
          title="Load a file on a branch"
          crumbs={[{ label: 'Sources', to: '/sources' }]}
        />
        <CsvUploadReview
          key={search.upload ?? 'new'}
          env={env}
          initial={upload}
          onRetained={(id) =>
            void navigate({ search: { env, tab: 'upload', upload: id } })
          }
          onReclaimed={() =>
            void navigate({ search: { env, tab: 'retained', archived: true } })
          }
        />
      </>
    )
  const connected = `${views.connected} ${number(items.length)}${next_cursor ? '+' : ''}`
  return (
    <>
      <PageHeader
        title="Sources"
        views={
          <Segmented<View>
            aria-label="What to show"
            value={search.tab}
            onValueChange={(tab) => void navigate({ search: { env, tab } })}
            options={shownViews
              .filter(
                (value) =>
                  value !== 'workbooks' ||
                  value === search.tab ||
                  offers(kinds, 'workbooks'),
              )
              .map((value) => ({
                value,
                label: value === 'connected' ? connected : views[value],
              }))}
          />
        }
        actions={
          search.tab === 'workbooks' ? (
            <Link
              to="/workbooks/new"
              search={{ env }}
              className={buttonVariants()}
            >
              <UploadIcon />
              Choose a workbook
            </Link>
          ) : offers(kinds, 'csv-table') ? (
            <Link
              to="/file-tables/new"
              search={{ env }}
              className={buttonVariants()}
            >
              <UploadIcon />
              Upload a file
            </Link>
          ) : undefined
        }
      />
      <Shown view={search.tab} />
    </>
  )
}

function Shown({ view }: { view: View }) {
  const data = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const { env } = data
  if (view === 'loads' && data.loads)
    return <LoadsInventory key={env} data={data.loads} />
  if (view === 'retained' && data.retained)
    return (
      <UploadInventory
        env={env}
        branches={offers(data.kinds, 'file-upload')}
        items={data.retained.items}
        total={data.retained.total}
        archived={Boolean(search.archived)}
        onReclaimed={() => void router.invalidate()}
        onArchived={(archived) =>
          void navigate({ search: { env, tab: 'retained', archived } })
        }
      />
    )
  if (view === 'workbooks' && data.layouts)
    return <WorkbookLayouts env={env} read={data.layouts} />
  if (view === 'add')
    return (
      <SourceKindPicker
        kinds={data.kinds}
        onUpload={(flow) =>
          void (flow === 'csv-table'
            ? navigate({ to: '/file-tables/new', search: { env } })
            : flow === 'workbooks'
              ? navigate({ to: '/workbooks/new', search: { env } })
              : navigate({ search: { env, tab: 'upload' } }))
        }
      />
    )
  return <Connected />
}

function Connected() {
  const data = Route.useLoaderData()
  const { pick, cursor } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const { env, items, jobs, observed_at: now, next_cursor: next } = data
  const show = (id: string | undefined, replace: boolean) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace,
      resetScroll: false,
    })
  const open = (id: string) => show(id, pick !== undefined)
  const page = (to: string | undefined) =>
    void navigate({ search: { env, tab: 'connected', cursor: to } })
  const picking = usePicked(items, ({ id }) => id, pick, open)
  return (
    <Split
      name="sources"
      side="detail"
      picked={pick !== undefined && picking.row !== undefined}
      list={
        <>
          <SourceRows
            rows={items}
            zone={zone}
            now={now}
            picked={picking.id}
            onPick={open}
            empty={
              <>
                No table is loaded from a source yet.{' '}
                <Link to="/sources" search={{ env, tab: 'add' }}>
                  Add a source
                </Link>
                , or look at the tables that are there in{' '}
                <Link to="/assets" search={{ env }}>
                  Tables
                </Link>
                .
              </>
            }
          />
          {next || cursor ? (
            <ListPad className="flex items-center gap-1.5">
              <Button
                variant="outline"
                size="sm"
                disabled={!cursor}
                onClick={() => page(undefined)}
              >
                Back to the first
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={!next}
                onClick={() => page(next ?? undefined)}
              >
                Next
              </Button>
            </ListPad>
          ) : null}
          {jobs.state === 'unavailable' ? (
            <ListPad>
              <Said tone="warn">The jobs could not be read. {jobs.error}</Said>
            </ListPad>
          ) : null}
        </>
      }
      detail={
        picking.row ? (
          <SourcePane
            key={picking.row.id}
            env={env}
            source={picking.row}
            jobs={jobs}
            zone={zone}
            now={now}
            previous={picking.previous}
            next={picking.next}
            onBack={() => show(undefined, true)}
          />
        ) : undefined
      }
    />
  )
}

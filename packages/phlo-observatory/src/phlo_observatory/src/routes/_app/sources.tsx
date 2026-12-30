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
import { AddedTabPage, useAddedTabs } from '@/components/phlo/extension-slots'
import { leadsTo } from '@/lib/added-pages'
import { getLoads } from '@/lib/data/api/loads'
import { LoadsInventory } from '@/components/sources/loads'
import {
  getCsvUploadForNavigation,
  listCsvUploads,
} from '@/lib/data/api/uploads'
import { CsvUploadReview } from '@/components/sources/csv-upload'
import { UploadInventory } from '@/components/sources/upload-history'
import { SourcePane, SourceRows } from '@/components/sources/source-list'
import { SourceKindPicker } from '@/components/sources/source-kinds'
import { buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { useDomains } from '@/components/phlo/domain'
import { NO_DOMAIN } from '@/lib/domains'
import { useTimeZone } from '@/lib/time'
import { number } from '@/lib/words'
import type { SourceKind } from '@/lib/data/api/sources'

export const Route = createFileRoute('/_app/sources')({
  validateSearch: z.object({
    tab: z
      // One of its own, or one that an installed package adds.
      .string()
      .default('connected')
      .catch('connected'),
    archived: z.boolean().optional().catch(undefined),
    upload: z
      .string()
      .regex(/^[a-f0-9]{32}$/)
      .optional()
      .catch(undefined),
    /** The source beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({
    env: search.env,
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
      ...(await getSources({ data: { env: deps.env } })),
      kinds: await readSourceKinds(),
      loads:
        deps.tab === 'loads'
          ? await getLoads({ data: { env: deps.env } })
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
  add: 'Add a source',
}
const slot = 'sources.tabs'

function SourcesPage() {
  const { env, items, kinds, upload } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const tabs = useAddedTabs(slot)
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
  const { connected, add, ...others } = views
  const options = [
    { value: 'connected', label: `${connected} ${number(items.length)}` },
    ...Object.entries(others).map(([value, label]) => ({ value, label })),
    ...tabs.map(({ name, title }) => ({ value: name, label: title })),
    { value: 'add', label: add },
  ]
  const button = tabs.find(({ name }) => name === search.tab)?.button
  return (
    <>
      <PageHeader
        title="Sources"
        views={
          <Segmented
            aria-label="What to show"
            value={
              options.some(({ value }) => value === search.tab)
                ? search.tab
                : 'connected'
            }
            onValueChange={(tab) => void navigate({ search: { env, tab } })}
            options={options}
          />
        }
        actions={
          button ? (
            <Link {...leadsTo(button.to, { env })} className={buttonVariants()}>
              <UploadIcon />
              {button.title}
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

function Shown({ view }: { view: string }) {
  const data = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const { env } = data
  const added = useAddedTabs(slot).find(({ name }) => name === view)
  if (added) return <AddedTabPage key={view} tab={added} props={{ env }} />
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
  if (view === 'add')
    return (
      <SourceKindPicker
        kinds={data.kinds}
        onUpload={({ flow, page }) =>
          void (page
            ? navigate(leadsTo(page, { env }))
            : flow === 'csv-table'
              ? navigate({ to: '/file-tables/new', search: { env } })
              : navigate({ search: { env, tab: 'upload' } }))
        }
      />
    )
  return <Connected />
}

function Connected() {
  const data = Route.useLoaderData()
  const { pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const { env, items, jobs, observed_at: now } = data
  const show = (id: string | undefined, replace: boolean) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace,
      resetScroll: false,
    })
  const open = (id: string) => show(id, pick !== undefined)
  const { rows, groups } = useDomains(
    items,
    (item) => item.domain ?? NO_DOMAIN,
    {
      isBehind: ({ freshness_status: status }) => status === 'stale',
    },
  )
  const picking = usePicked(rows, ({ id }) => id, pick, open)
  return (
    <Split
      name="sources"
      side="detail"
      picked={pick !== undefined && picking.row !== undefined}
      list={
        <>
          <SourceRows
            groups={groups}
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

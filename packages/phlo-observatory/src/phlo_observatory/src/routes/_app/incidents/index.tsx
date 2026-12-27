/** What went wrong, who looks at it, and a way to write down something new. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  useNavigate,
  useRouter,
} from '@tanstack/react-router'
import { PlusIcon } from 'lucide-react'
import { z } from 'zod'
import {
  createIncident,
  getIncidentList,
  incidentOperationKey,
} from '@/lib/data/api/incidents'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { buttonVariants } from '@/components/ui/button'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { number } from '@/lib/words'
import { Said } from '@/components/ui/notice'
import { Split, usePicked } from '@/components/ui/split'
import {
  IncidentFilters,
  IncidentPane,
  IncidentRows,
  applyFilters,
} from '@/components/incidents/list'
import { Segmented } from '@/components/ui/toggle-group'
import { NewIncidentDialog } from '@/components/incidents/new-incident-dialog'
import { getAllTables } from '@/lib/data/api/tables'
import type { Filters } from '@/components/incidents/list'
import type { NewIncidentValues } from '@/components/incidents/new-incident-dialog'

export const Route = createFileRoute('/_app/incidents/')({
  validateSearch: z.object({
    dialog: z.enum(['new-incident']).optional(),
    view: z.enum(['open', 'resolved']).optional(),
    /** The incident beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps }) => {
    const [list, tables] = await Promise.all([
      getIncidentList({ data: deps.env }),
      getAllTables({ data: { env: deps.env, sort: 'name' } }).catch(() => null),
    ])
    return {
      ...list,
      tables: tables ?? [],
      observed_at: new Date().toISOString(),
    }
  },
  head: () => ({ meta: [{ title: 'Incidents · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: IncidentsPage,
})

function IncidentsPage() {
  const data = Route.useLoaderData()
  const zone = useTimeZone()
  useRefresh(30)
  const incidents = data.incidents.map((incident) => ({
    ...incident,
    layers: Array.from(
      new Set(
        data.tables
          .filter(
            (table) =>
              incident.asset_ids.includes(table.asset_id) ||
              incident.asset_ids.includes(table.asset_id.replaceAll('/', '.')),
          )
          .flatMap((table) => table.layer ?? []),
      ),
    ),
  }))
  const { env, dialog, view = 'open', pick } = Route.useSearch()
  const navigate = useNavigate({ from: Route.fullPath })
  const router = useRouter()
  const [filters, setFilters] = React.useState<Filters>({})
  const [creating, setCreating] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const open = incidents.filter((incident) => incident.status !== 'resolved')
  const resolved = incidents.filter(
    (incident) => incident.status === 'resolved',
  )
  const listed = view === 'resolved' ? resolved : open
  const shown = applyFilters(listed, filters).sort(
    (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
  )
  const show = (id: string | undefined, replace: boolean) =>
    void navigate({
      search: (current) => ({ ...current, pick: id }),
      replace,
      resetScroll: false,
    })
  const pickOne = (id: string) => show(id, pick !== undefined)
  const picking = usePicked(shown, ({ id }) => id, pick, pickOne)
  const close = () =>
    navigate({
      search: (current) => ({ ...current, dialog: undefined }),
      replace: true,
    })

  async function create(values: NewIncidentValues) {
    setCreating(true)
    setError(undefined)
    try {
      const intent = JSON.stringify(values)
      const key = incidentOperationKey(env, 'new', 'create', intent)
      const created = await createIncident({
        data: {
          env,
          idempotency_key: key,
          asset_id: values.assets[0],
          kind: values.kind,
          title: values.title,
          evidence_id: `manual:${key}`,
          evidence: { description: values.description, source: 'observatory' },
          severity: values.severity,
          owner: values.owner || null,
          asset_ids: values.assets,
          description: values.description,
          notify_qa: values.notifyQa,
          pause_downstream: values.pauseDownstream,
        },
      })
      close()
      await router.invalidate()
      if (
        created.effects.some(
          (effect) =>
            effect.status !== 'delivered' || effect.schedules?.length === 0,
        )
      )
        await navigate({
          to: '/incidents/$incidentId',
          params: { incidentId: created.id },
          search: { env },
        })
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Could not create incident.',
      )
    } finally {
      setCreating(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Incidents"
        views={
          <Segmented
            aria-label="Which incidents"
            value={view}
            onValueChange={(value) =>
              void navigate({
                search: (current) => ({
                  ...current,
                  pick: undefined,
                  view: value === 'resolved' ? 'resolved' : undefined,
                }),
              })
            }
            options={[
              { value: 'open', label: `Open ${number(open.length)}` },
              {
                value: 'resolved',
                label: `Resolved ${number(resolved.length)}`,
              },
            ]}
          />
        }
        actions={
          <Link
            to="/incidents"
            search={{ env, dialog: 'new-incident' }}
            className={buttonVariants()}
          >
            <PlusIcon /> New incident
          </Link>
        }
      />
      <Split
        name="incidents"
        side="detail"
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <>
            {incidents.length ? (
              <IncidentFilters
                incidents={incidents}
                filters={filters}
                onPick={(next) => {
                  setFilters(next)
                  if (pick !== undefined) show(undefined, true)
                }}
              />
            ) : null}
            <IncidentRows
              rows={shown}
              now={data.observed_at}
              picked={picking.id}
              onPick={pickOne}
              empty={
                listed.length
                  ? 'No incident matches.'
                  : view === 'resolved'
                    ? 'No incident has been resolved yet.'
                    : 'Nothing is wrong that anyone has written down.'
              }
            />
            {data.truncated ? (
              <Said className="px-3 py-2">
                These are the first 500. Resolve some to see the others.
              </Said>
            ) : null}
          </>
        }
        detail={
          picking.row ? (
            <IncidentPane
              key={picking.row.id}
              env={env}
              incident={picking.row}
              zone={zone}
              previous={picking.previous}
              next={picking.next}
              onBack={() => show(undefined, true)}
            />
          ) : undefined
        }
      />
      <NewIncidentDialog
        open={dialog === 'new-incident'}
        assets={data.tables.map((table) => table.asset_id)}
        owners={Array.from(
          new Set(incidents.flatMap((incident) => incident.owner ?? [])),
        ).sort()}
        busy={creating}
        error={error}
        onClose={close}
        onCreate={create}
      />
    </>
  )
}

/** What people asked the language model, and exactly what it was sent. */
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getAsked } from '@/lib/data/api/assistant'
import { flo } from '@/lib/upkeep'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { AskedDetail, endOf, kindOf } from '@/components/ask/asked-detail'
import { AdminsOnly } from '@/components/host/admins-only'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { StateMark } from '@/components/ui/marks'
import { Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { RecordedAsk } from '@/lib/data/api/assistant'
import type { Column } from '@/components/ui/table'

export const Route = createFileRoute('/_app/settings/asked')({
  validateSearch: z.object({
    /** The question beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps: { env } }) => getAsked({ data: { env } }),
  head: () => ({ meta: [{ title: 'What people asked · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: AskedPage,
})

const columns = (
  zone: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<RecordedAsk>> => [
  {
    key: 'when',
    head: 'When',
    width: '112px',
    className: 'text-muted-foreground tabular-nums',
    cell: (ask) => dayAndClock(ask.asked_at, zone),
  },
  {
    key: 'what',
    head: 'What',
    phone: 'line',
    title: (ask) => ask.text ?? undefined,
    cell: (ask) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={endOf(ask)[0]} />
        <RowButton
          onClick={() => onPick(ask.id)}
          aria-current={ask.id === picked ? 'true' : undefined}
          className="truncate"
        >
          {ask.text || kindOf(ask)}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'who',
    head: 'Who',
    width: '30%',
    title: (ask) => ask.person,
    cell: (ask) => (ask.person === flo ? 'Flo, by itself' : ask.person),
  },
]

function AskedPage() {
  const found = Route.useLoaderData()
  return found ? (
    <Asked items={found.items} />
  ) : (
    <AdminsOnly
      page="What people asked"
      title="Only admins see what people asked"
    >
      Your own questions are in the chat, under its earlier ones.
    </AdminsOnly>
  )
}

function Asked({ items }: { items: Array<RecordedAsk> }) {
  const { pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const open = (id: string | undefined) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace: pick !== undefined,
      resetScroll: false,
    })
  const picking = usePicked(items, (ask) => ask.id, pick, open)
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Settings', to: '/settings', search: { show: 'assistant' } },
        ]}
        title="What people asked"
        meta={items.length === 200 ? 'The last 200' : undefined}
      />
      <Split
        name="asked"
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <DataTable
            label="Questions"
            frameless
            stacks
            rows={items}
            rowKey={(ask) => ask.id}
            isSelected={(ask) => ask === picking.row}
            columns={columns(zone, picking.id, open)}
            empty="Nobody asked anything yet."
          />
        }
        detail={
          picking.row ? (
            <AskedDetail
              key={picking.row.id}
              ask={picking.row}
              zone={zone}
              previous={picking.previous}
              next={picking.next}
              onBack={() => open(undefined)}
            />
          ) : undefined
        }
      />
    </>
  )
}

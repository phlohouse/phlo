/** What agents asked to do. A person approves it here, or says no, and sees how it went. */
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { BotIcon } from 'lucide-react'
import { z } from 'zod'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Permissions } from '@/components/requests/permissions'
import { RequestPane } from '@/components/requests/request-pane'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import {
  BackToList,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { getHostJobs } from '@/lib/data/api/host'
import {
  getAgentActions,
  getAgentRequest,
  getAgentRequests,
} from '@/lib/data/api/requests'
import { about, requestTone, stateWords, waits } from '@/lib/requests'
import { ago } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { counted } from '@/lib/words'
import type { AgentRequests, RequestInShort } from '@/lib/data/api/requests'

export const Route = createFileRoute('/_app/requests')({
  validateSearch: z.object({
    /** The request beside the list. */
    pick: z.string().optional().catch(undefined),
    show: z.enum(['permissions']).optional().catch(undefined),
  }),
  loaderDeps: ({ search: { env, show } }) => ({ env, show }),
  loader: async ({ deps: { env, show } }) => {
    const [requests, permissions] = await Promise.all([
      getAgentRequests({ data: { env } }),
      show
        ? Promise.all([
            getAgentActions({ data: { env } }),
            getHostJobs({ data: { env } }),
          ]).then(([actions, jobs]) => ({ actions, admin: jobs !== null }))
        : null,
    ])
    return { requests, permissions, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Agent requests · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: RequestsPage,
})

function RequestsPage() {
  const { requests, permissions, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const navigate = useNavigate()
  return (
    <>
      <PageHeader
        title="Agent requests"
        meta={
          requests.waiting
            ? `${counted(requests.waiting, 'request')} to decide about`
            : 'Nothing waits for you'
        }
        views={
          <Segmented
            aria-label="What to show"
            value={permissions ? 'permissions' : 'requests'}
            options={[
              { value: 'requests', label: 'Requests' },
              { value: 'permissions', label: 'What agents may do' },
            ]}
            onValueChange={(show) =>
              void navigate({
                to: '/requests',
                search: {
                  env,
                  show: show === 'permissions' ? show : undefined,
                },
              })
            }
          />
        }
      />
      {permissions ? (
        <Permissions env={env} {...permissions} />
      ) : (
        <Asked requests={requests} now={now} />
      )}
    </>
  )
}

function Asked({ requests, now }: { requests: AgentRequests; now: string }) {
  const { env, pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const waiting = requests.items.filter(waits)
  const others = requests.items.filter((request) => !waits(request))
  const picking = usePicked([...waiting, ...others], ({ id }) => id, pick, open)
  const { id } = picking
  const busy = requests.items.some(({ state }) => state === 'running')
  useRefresh(busy ? 1 : 10)
  const read = useRead(
    ['agent-request', env, id],
    () => getAgentRequest({ data: { env, id: id ?? '' } }),
    id !== undefined,
  )
  const line = (request: RequestInShort) => (
    <PickLine
      key={request.id}
      mark={<StateMark tone={requestTone(request.state)} />}
      title={request.title}
      when={ago(request.asked_at, now)}
      picked={request.id === id}
      onPick={() => open(request.id)}
    >
      {waits(request)
        ? about(request)
        : stateWords({ ...request, undone_by: null })}
    </PickLine>
  )
  if (!requests.items.length && !pick) return <NothingYet />
  return (
    <Split
      name="requests"
      side="slim"
      picked={pick !== undefined}
      list={
        <>
          <ListStrip title="Waiting for a person">{waiting.length}</ListStrip>
          {waiting.length ? (
            <PickLines label="Requests that wait">
              {waiting.map(line)}
            </PickLines>
          ) : (
            <ListPad className="text-[13px] text-text-2">
              Nothing waits for you.
            </ListPad>
          )}
          {others.length ? (
            <>
              <ListStrip title="Decided">{others.length}</ListStrip>
              <PickLines label="Requests that were decided">
                {others.map(line)}
              </PickLines>
            </>
          ) : null}
        </>
      }
      detail={
        read.value ? (
          <RequestPane
            key={read.value.id}
            env={env}
            request={read.value}
            now={now}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
            onUndone={open}
          />
        ) : (
          <ListPad>
            <BackToList onBack={back} />
            {read.error ? <Notice tone="bad">{read.error}</Notice> : null}
          </ListPad>
        )
      }
    />
  )
}

function NothingYet() {
  return (
    <ListPad>
      <EmptyState
        title="No agent asked for anything yet"
        icon={<BotIcon className="size-3" />}
      >
        An agent that uses phlo over MCP can look at everything you can. When it
        wants to change something, it asks here and waits for you.
      </EmptyState>
    </ListPad>
  )
}

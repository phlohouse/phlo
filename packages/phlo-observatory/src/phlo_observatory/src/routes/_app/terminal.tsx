/** A shell on the lakehouse's own computer, for administrators, where phlo.yaml allows it. */
import * as React from 'react'
import {
  createFileRoute,
  getRouteApi,
  useNavigate,
  useRouter,
} from '@tanstack/react-router'
import { PanelBottomIcon } from 'lucide-react'
import { CommandLine } from '@/components/activity/command-line'
import { Bullets } from '@/components/host/change-dialog'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { useTerminals } from '@/components/terminal/terminals'
import { TerminalWindow } from '@/components/terminal/window'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { keepRole } from '@/lib/data/api/role'
import type { Terminals } from '@/lib/data/api/terminals'

const appRoute = getRouteApi('/_app')

export const Route = createFileRoute('/_app/terminal')({
  head: () => ({ meta: [{ title: 'Terminal · phlo' }] }),
  component: TerminalPage,
})

const useful = [
  ['phlo status', 'How everything is'],
  ['phlo why last-failed', 'Why the last run failed'],
  ['phlo monitor', 'Watch the lakehouse live'],
  ['phlo logs', 'What happens now, and what is unusual'],
] as const

function TerminalPage() {
  const terminals = useTerminals()
  const { env } = Route.useSearch()
  const navigate = useNavigate()
  const access = terminals?.access
  if (!terminals || access === undefined) return <PageSkeleton />
  const ready = access?.on && access.helper_running
  return (
    <>
      <PageHeader
        title="Terminal"
        meta={ready ? 'On the lakehouse’s computer' : undefined}
        actions={
          ready ? (
            <Button
              variant="outline"
              onClick={() => {
                terminals.setDocked(true)
                void navigate({ to: '/', search: { env } })
              }}
            >
              <PanelBottomIcon className="size-3.5" />
              Keep it below other pages
            </Button>
          ) : undefined
        }
      />
      {ready ? (
        <Ready access={access} />
      ) : (
        <PageBody>
          <NotReady
            access={access}
            unknown={terminals.unknown}
            onLook={() => void terminals.look()}
          />
        </PageBody>
      )}
    </>
  )
}

function Ready({ access }: { access: Terminals }) {
  const terminals = useTerminals()
  const asked = React.useRef(false)
  const none = terminals?.tabs.length === 0
  React.useEffect(() => {
    // Someone who comes here wants one. After they close the last, they say when.
    if (asked.current || !none || access.items.length) return
    asked.current = true
    void terminals?.open()
  }, [none, access, terminals])
  return (
    <div className="flex min-h-0 flex-1 flex-col @max-two/page:overflow-y-auto @two/page:flex-row">
      <div className="flex min-h-0 min-w-0 flex-1 @max-two/page:min-h-[60svh]">
        <TerminalWindow />
      </div>
      <SidePanel name="terminal" usual={280} aria-label="About the terminal">
        <SideSection title="Useful here">
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {useful.map(([command, does]) => (
              <li key={command}>
                <Button
                  variant="link"
                  className="font-mono text-[12.5px]"
                  onClick={() => terminals?.typeIn(`${command}\n`)}
                >
                  {command}
                </Button>
                <span className="block text-text-3">{does}</span>
              </li>
            ))}
          </ul>
        </SideSection>
        <SideSection title="Good to know">
          <Bullets points={goodToKnow(access)} />
        </SideSection>
      </SidePanel>
    </div>
  )
}

const goodToKnow = ({ signed_in: signedIn }: Terminals) => [
  'This is the shell of the person who started phlo. It can do all that they can.',
  signedIn
    ? 'Only admins get one, and only you see yours. The audit log says who opened one.'
    : 'Nobody signs in to this lakehouse, so everyone who can open this page gets this shell.',
  'What runs here goes on when you leave the page. After half an hour without you, it ends.',
]

/** For someone who gets none: because of who they are, or of the role they picked. */
function NotForYou() {
  const { me } = appRoute.useLoaderData()
  const router = useRouter()
  if (!me.role)
    return (
      <EmptyState title="Only admins can open a terminal">
        It gives a shell on the lakehouse’s own computer.
      </EmptyState>
    )
  return (
    <EmptyState
      title={`You work as ${me.role} now`}
      action={
        <Button
          variant="outline"
          onClick={() => {
            keepRole(null)
            void router.invalidate()
          }}
        >
          Work with all my roles
        </Button>
      }
    >
      That role can’t open a terminal. An admin can, when no other role is
      picked.
    </EmptyState>
  )
}

function NotReady({
  access,
  unknown,
  onLook,
}: {
  access: Terminals | null
  unknown: string | null
  onLook: () => void
}) {
  if (unknown !== null)
    return (
      <EmptyState
        title="phlo could not say whether you can open a terminal"
        action={
          <Button variant="outline" onClick={onLook}>
            Look again
          </Button>
        }
      >
        {unknown}
      </EmptyState>
    )
  if (!access) return <NotForYou />
  const [title, about, command] = access.on
    ? ([
        'phlo’s helper is not running',
        'It opens terminals on the lakehouse’s computer. Start it in the project’s folder there.',
        'phlo helper start',
      ] as const)
    : ([
        'Terminals are turned off',
        access.not_from_here === null
          ? 'A terminal here is a shell of the person who started phlo, and can do all that they can. Only this computer can open Observatory now, so you can turn it on from here:'
          : 'A terminal here is a shell of the person who started phlo, and can do all that they can. So only the lakehouse’s own computer can turn it on, in the project’s folder:',
        'phlo settings set terminal.enabled=true',
      ] as const)
  return (
    <div className="flex flex-col items-start gap-3 text-[13px]">
      <Heading>{title}</Heading>
      <p className="m-0 text-text-2">{about}</p>
      <div className="w-full">
        <CommandLine command={command} />
      </div>
      {access.on || access.not_from_here === null ? null : (
        <p className="m-0 text-text-3">
          Why not from this page: {access.not_from_here}
        </p>
      )}
      {access.on || access.signed_in ? null : (
        <Notice tone="warn" className="w-full">
          Nobody signs in to this lakehouse. With terminals on, everyone who can
          open Observatory gets this shell.
        </Notice>
      )}
      <Button variant="outline" onClick={onLook}>
        Look again
      </Button>
    </div>
  )
}

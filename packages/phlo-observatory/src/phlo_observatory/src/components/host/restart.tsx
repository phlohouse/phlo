/** Restarts a service from any page that shows one. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { HostChangeDialog } from '@/components/host/change-dialog'
import type { HostChange } from '@/components/host/change-dialog'
import type { HostJobs } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const restartOf = (id: string): HostChange => ({
  kind: 'services.restart',
  details: { services: [id] },
  title: `Restart ${id}`,
  changes: [
    `${id} stops and starts again. What needs it waits or fails until it is back, mostly within a minute or two.`,
    'A run that is using it now can fail. Try such a run again afterwards.',
  ],
  stays: ['Your data, settings and passwords.', 'The other services keep on.'],
  command: `phlo services restart --service ${id}`,
  action: `Restart ${id}`,
  doing: `Restarting ${id}`,
  done: `${id} restarted. The list shows how it is doing.`,
})

/**
 * The dialog that restarts a service, and how to open it. While it is open the
 * page must not read itself again: a restart can take the API away, and the
 * page would go with it.
 */
export function useRestart(env: Env, host: HostJobs | null) {
  const router = useRouter()
  const [service, setService] = React.useState<string | null>(null)
  return {
    going: service !== null,
    // Only someone who may ask the computer for things gets its jobs.
    restart: host ? setService : null,
    dialog: service ? (
      <HostChangeDialog
        env={env}
        change={restartOf(service)}
        helperRuns={host?.helper.running ?? false}
        onClose={() => {
          setService(null)
          void router.invalidate()
        }}
        onDone={() => void router.invalidate()}
      />
    ) : null,
  }
}

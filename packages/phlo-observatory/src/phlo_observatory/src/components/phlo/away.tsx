/** Says that nothing answers these pages now, and what to do when it stays that way. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { UnplugIcon } from 'lucide-react'
import { CommandLine } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { answers, useAway, useComesBack } from '@/lib/reach'
import { clock, useTimeZone } from '@/lib/time'
import { RunsContext } from '@/lib/use-runs'
import { useWork } from '@/lib/use-work'
import type { Env } from '@/lib/data/types'
import type { Away } from '@/lib/reach'

const names: Record<Away['who'], string> = {
  api: 'phlo’s API',
  observatory: 'Observatory’s own server',
}

/** These pages run commands through the API, so this one is only to copy. */
const StartServices = () => (
  <RunsContext value={() => null}>
    <CommandLine command="phlo services start" />
  </RunsContext>
)

/** Above a page that was fine: it stays, and gets no older than it has to. */
export function AwayStrip({ env }: { env: Env }) {
  const away = useAway()
  // The bar says that already, while something that was asked for takes them away.
  const meant = useWork(env)?.items.some(({ over, job }) => job && !over)
  const zone = useTimeZone()
  useComesBack(away !== null)
  return away && !meant ? (
    <Notice
      tone="warn"
      strip
      data-check="away"
      className="flex flex-col gap-1.5"
    >
      <span>
        {names[away.who]} has not answered since {clock(away.since, zone)}. This
        page shows what it was then, and goes on by itself when there is an
        answer. If that takes long, start it in the project’s folder on the
        lakehouse’s computer.
      </span>
      <StartServices />
    </Notice>
  ) : null
}

/** Instead of a page that could not be read. The menu beside it still works. */
export function AwayPage() {
  const who = useAway()?.who ?? 'api'
  const router = useRouter()
  const [asking, setAsking] = React.useState(false)
  useComesBack(true)
  const again = async () => {
    setAsking(true)
    try {
      if (await answers()) await router.invalidate()
    } finally {
      setAsking(false)
    }
  }
  return (
    <div
      className="flex flex-1 items-center justify-center p-8"
      data-check="page-problem"
    >
      <Notice
        tone="warn"
        className="flex w-full max-w-xl flex-col gap-3 rounded-xl p-5"
      >
        <Heading level={1} className="flex items-center gap-2">
          <UnplugIcon className="size-4 shrink-0" aria-hidden />
          <span>{names[who]} is not answering</span>
        </Heading>
        <span>
          Every page gets what it shows from there. It can be away for a moment
          while it restarts. phlo looks again every few seconds, and this page
          opens by itself when there is an answer.
        </span>
        <span>
          If it stays away, start it in the project’s folder on the lakehouse’s
          computer:
        </span>
        <StartServices />
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          disabled={asking}
          onClick={() => void again()}
        >
          {asking ? 'Looking' : 'Look again now'}
        </Button>
      </Notice>
    </div>
  )
}

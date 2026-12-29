/** What the lakehouse's computer says while it does something: its services, and its log. */
import { useFollowsEnd } from '@/lib/use-follows-end'
import { cn } from '@/lib/utils'
import { counted, sentence } from '@/lib/words'
import { fetchedWords, jobState } from '@/lib/work'
import { CommandLine } from '@/components/activity/command-line'
import { LogLines } from '@/components/activity/run-lines'
import { ProgressBar, StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Block, Line, Lines, ListPad } from '@/components/ui/split'
import type { Going, HostJob, HostJobWithLines } from '@/lib/data/api/host'
import type { MarkTone } from '@/components/ui/marks'

type Service = Going['services'][number]

const services: Record<Service['state'], [tone: MarkTone, says: string]> = {
  downloading: ['now', 'Downloading'],
  stopping: ['now', 'Stopping'],
  stopped: ['none', 'Stopped'],
  starting: ['now', 'Starting'],
  ready: ['ok', 'Running'],
  finished: ['ok', 'Done'],
  failed: ['bad', 'Did not start'],
}

const unseen: [tone: MarkTone, says: string] = ['none', '']

/** How each service that it touches is now, or was when these pages last saw it. */
export function JobServices({
  going,
  away = false,
}: {
  going: Going
  away?: boolean
}) {
  const fetched = fetchedWords(going)
  const { fetched_bytes: some, fetching_bytes: whole } = going
  if (!going.services.length && !fetched) return null
  const stays = going.services.filter(({ state }) => state !== 'finished')
  const ready = stays.filter(({ state }) => state === 'ready').length
  return (
    <Block
      title="Services"
      aside={
        away
          ? 'Not known just now'
          : fetched
            ? `Downloaded ${fetched}`
            : `${ready} of ${counted(stays.length, 'service')} running`
      }
    >
      {some !== null && whole ? (
        <div className="pb-2">
          <ProgressBar
            label={`Downloaded ${fetched}`}
            share={Math.min(1, some / whole)}
            bad={0}
          />
        </div>
      ) : null}
      <div className="@xl:columns-2 @xl:gap-8">
        <Lines label="Services">
          {going.services.map(({ name, state }) => {
            const [tone, words] = away ? unseen : services[state]
            return (
              <Line key={name} mark={<StateMark tone={tone} />} aside={words}>
                {name}
              </Line>
            )
          })}
        </Lines>
      </div>
    </Block>
  )
}

/** Why it did not work, or what there still is to know about it. */
export function JobSaid({ job }: { job: HostJob }) {
  if (job.left_alone)
    return (
      <Notice tone="warn" strip className="flex flex-col gap-2">
        <span>
          {job.state === 'waiting'
            ? 'This has not started: phlo’s helper on the lakehouse’s computer stopped. It starts when the helper runs again.'
            : 'phlo’s helper on the lakehouse’s computer stopped before this was finished, so it may be half done. Start the helper again to see how far it came, and to try again.'}
        </span>
        <CommandLine command="phlo helper start" />
      </Notice>
    )
  const state = jobState(job)
  if (state === 'running' || !job.said) return null
  if (state === 'worked')
    return (
      <Notice tone="warn" strip className="whitespace-pre-line">
        {sentence(job.said)}
      </Notice>
    )
  return (
    <Block title={state === 'stopped' ? 'It was stopped' : 'Why it stopped'}>
      <p className="m-0 [overflow-wrap:anywhere] whitespace-pre-line text-text-2">
        {sentence(job.said)}
      </p>
    </Block>
  )
}

/** Every line it wrote, with the newest in sight. */
export function JobLog({
  job,
  tall = false,
}: {
  job: HostJobWithLines
  /** On its page, where the log is the last thing. */
  tall?: boolean
}) {
  const follows = useFollowsEnd<HTMLDivElement>(job.lines.length)
  if (!job.lines.length)
    return (
      <ListPad>
        <Said>
          {jobState(job) === 'running'
            ? 'It has not said anything yet.'
            : 'It said nothing.'}
        </Said>
      </ListPad>
    )
  return (
    <div
      {...follows}
      className={cn('overflow-y-auto py-1.5', tall && 'max-h-[60dvh]')}
    >
      <LogLines
        label="What it says"
        zone="UTC"
        wraps
        lines={job.lines.map((text, key) => ({ key, level: 'info', text }))}
      />
    </div>
  )
}

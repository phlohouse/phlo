/** What the jobs list and the run timeline share: the address, the filters and the switch between them. */
import { Link } from '@tanstack/react-router'
import { z } from 'zod'
import { NO_DOMAIN } from '@/lib/domains'
import { cn } from '@/lib/utils'
import { number } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { Select } from '@/components/ui/select'
import type { Env } from '@/lib/data/types'
import type { Job } from './jobs'

export const jobStates = ['failed', 'worked', 'other', 'never'] as const

export const pipelineSearchSchema = z.object({
  q: z.string().optional().catch(undefined),
  last: z.enum(jobStates).optional().catch(undefined),
  domain: z.string().optional().catch(undefined),
  owner: z.string().optional().catch(undefined),
  source: z.string().optional().catch(undefined),
  saved: z.enum(['mine', 'release']).optional().catch(undefined),
})
export type PipelineSearch = z.infer<typeof pipelineSearchSchema>

const stateWords = {
  failed: 'Failed last time',
  worked: 'Worked last time',
  other: 'Running or stopped',
  never: 'Never ran',
}

/** The value that finds the jobs with no domain, no owner or no source. */
export const NOT_SAID = 'none'

const choices = (names: Array<string | null>, every: string, none: string) => {
  const known = [...new Set(names)].filter((name) => name !== null).sort()
  return [
    { value: '', label: every },
    ...known.map((name) => ({ value: name, label: name })),
    ...(names.includes(null) ? [{ value: NOT_SAID, label: none }] : []),
  ]
}

export function JobFilters({
  jobs,
  counts,
  search,
  onPick,
}: {
  jobs: Array<Job>
  /** How many jobs there are of each state. */
  counts: Record<(typeof jobStates)[number], number>
  search: PipelineSearch
  onPick: (next: PipelineSearch) => void
}) {
  const domains = choices(
    jobs.flatMap((job) => (job.domains.length ? job.domains : [null])),
    'Every domain',
    NO_DOMAIN,
  )
  const owners = choices(
    jobs.flatMap((job) => (job.owners.length ? job.owners : [null])),
    'Every owner',
    'No owner',
  )
  const sources = choices(
    jobs.map((job) => job.source),
    'Every source',
    'No source',
  )
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
      <SearchBox
        value={search.q ?? ''}
        placeholder="Find a job"
        onChange={(q) => onPick({ q: q || undefined })}
        className="w-full min-w-40 @min-[40rem]/page:flex-1"
      />
      <Select
        aria-label="How it went"
        className="w-[158px]"
        value={search.last ?? ''}
        onValueChange={(state) => onPick({ last: state || undefined })}
        options={[
          { value: '' as const, label: 'Every job' },
          ...jobStates.map((state) => ({
            value: state,
            label: `${stateWords[state]} ${number(counts[state])}`,
          })),
        ]}
      />
      {domains.length > 2 || search.domain ? (
        <Select
          aria-label="Domain"
          className="w-[142px]"
          value={search.domain ?? ''}
          onValueChange={(domain) => onPick({ domain: domain || undefined })}
          options={domains}
        />
      ) : null}
      {owners.length > 2 || search.owner ? (
        <Select
          aria-label="Owner"
          className="w-[142px]"
          value={search.owner ?? ''}
          onValueChange={(owner) => onPick({ owner: owner || undefined })}
          options={owners}
        />
      ) : null}
      {sources.length > 2 || search.source ? (
        <Select
          aria-label="Source"
          className="w-[142px]"
          value={search.source ?? ''}
          onValueChange={(source) => onPick({ source: source || undefined })}
          options={sources}
        />
      ) : null}
      {jobs.some((job) => job.owners.length || job.feeds_batch_release) ? (
        <Select
          aria-label="Which jobs"
          className="w-[158px]"
          value={search.saved ?? ''}
          onValueChange={(saved) => onPick({ saved: saved || undefined })}
          options={[
            { value: '', label: 'Anyone’s jobs' },
            { value: 'mine', label: 'My jobs' },
            { value: 'release', label: 'Feeds batch release' },
          ]}
        />
      ) : null}
    </div>
  )
}

/** "List" or "Timeline". Real links, styled like the segmented control. */
export function ViewSwitch({
  current,
  env,
}: {
  current: 'list' | 'timeline'
  env: Env
}) {
  const item =
    'flex h-[26px] items-center rounded-md px-2.5 text-[13px] text-text-3 hover:text-foreground'
  const on = 'bg-card text-foreground shadow-[0_0_0_1px_var(--border)]'
  return (
    <nav
      aria-label="Jobs view"
      className="inline-flex rounded-lg border border-border bg-raised p-0.5"
    >
      <Link
        to="/pipelines"
        search={(previous) => ({ ...previous, env, pick: undefined })}
        aria-current={current === 'list' ? 'page' : undefined}
        className={cn(item, current === 'list' && on)}
      >
        List
      </Link>
      <Link
        to="/pipelines/timeline"
        search={(previous) => ({
          ...previous,
          env,
          range: previous.range === '7d' ? '7d' : '24h',
        })}
        aria-current={current === 'timeline' ? 'page' : undefined}
        className={cn(item, current === 'timeline' && on)}
      >
        Timeline
      </Link>
    </nav>
  )
}

/** What a reason still stops: tables, and jobs that build none. */
import { counted, listed } from './words'
import type { FailureReason } from './data/api/activity'

type State = FailureReason['jobs'][number]['state']
/** Whether this reason holds nothing against a table or job any more. */
export const isPast = (state: State) =>
  state === 'recovered' || state === 'replaced'

type Stops = Pick<FailureReason, 'stopped_count' | 'retrying_count' | 'jobs'>

export const standingJobs = ({ jobs }: Pick<Stops, 'jobs'>) =>
  jobs.filter((job) => !isPast(job.state))

/** How many tables and jobs it still stops. */
export const standingCount = (reason: Stops) =>
  reason.stopped_count + standingJobs(reason).length

export const isStanding = (reason: Stops) => standingCount(reason) > 0

/** Why a reason stops nothing any more. */
export const overWords = ({
  gone_count: gone,
  recovered_count: recovered,
  replaced_count: replaced,
  jobs,
}: Pick<
  FailureReason,
  'gone_count' | 'recovered_count' | 'replaced_count' | 'jobs'
>) =>
  replaced
    ? recovered || gone || jobs.length
      ? 'Some of what it stopped fails for another reason now.'
      : 'What it stopped fails for another reason now.'
    : !gone
      ? 'Everything it stopped has worked since.'
      : recovered || jobs.length
        ? 'What it stopped has worked since, or is no longer in the project.'
        : 'What it stopped is no longer in the project.'

const day = /^\d{4}-\d{2}-\d{2}$/

/** "2025-03-10 and 2025-03-12", or "12 days" when there are more than a few. */
export const missingWords = ({
  missing,
  missing_count: count,
}: Pick<FailureReason, 'missing' | 'missing_count'>) =>
  count <= 3
    ? listed(missing)
    : missing.every((part) => day.test(part))
      ? counted(count, 'day')
      : counted(count, 'partition')

/** Whether everything it still stops has been started again. */
export const isRetrying = (reason: Stops) =>
  isStanding(reason) &&
  reason.retrying_count === reason.stopped_count &&
  standingJobs(reason).every((job) => job.state === 'retrying')

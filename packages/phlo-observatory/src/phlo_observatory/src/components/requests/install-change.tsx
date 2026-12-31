/** What installing something changes in the project, before someone says yes to it. */
import { FileChanges } from '@/components/host/file-changes'
import { PointList } from '@/components/host/points'
import { Notice, Said } from '@/components/ui/notice'
import { getPackagesChange, getToolChange } from '@/lib/data/api/tools'
import { installPoints, obstacle } from '@/lib/tools'
import { useRead } from '@/lib/use-read'
import type { RequestStep } from '@/lib/data/api/requests'
import type { Env } from '@/lib/data/types'

const whileItLooks = 1500

type Asked = Pick<RequestStep, 'action' | 'arguments'>

/** What a step installs, or null when it installs nothing. */
function installs({ action, arguments: given }: Asked) {
  if (action === 'tools.add' && typeof given.name === 'string')
    return { tool: given.name }
  if (action === 'packages.add' && Array.isArray(given.packages))
    return { packages: given.packages.map(String) }
  return null
}

export function InstallChange({ env, step }: { env: Env; step: RequestStep }) {
  const what = installs(step)
  const read = useRead(
    ['install', env, what],
    () =>
      what?.packages
        ? getPackagesChange({ data: { env, packages: what.packages } })
        : getToolChange({
            data: { env, name: what?.tool ?? '', way: 'add' as const },
          }),
    what !== null && step.state === 'waiting',
    { every: (look) => (look?.looking ? whileItLooks : undefined) },
  )
  if (!what || step.state !== 'waiting') return null
  const { value: look, error } = read
  const change = look?.result
  if (!change)
    return read.pending || look?.looking ? (
      <Said>Looking at what this changes…</Said>
    ) : (
      <Said>{error ?? look?.said}</Said>
    )
  const why = obstacle(change)
  return (
    <div className="flex flex-col gap-2">
      {why ? <Notice tone="bad">{why}</Notice> : null}
      {change.needs.length ? (
        <Notice tone="warn">
          It only starts once these are saved under Passwords:{' '}
          {change.needs.map(({ setting }) => setting).join(', ')}.
        </Notice>
      ) : null}
      <PointList points={installPoints(change)} />
      {change.complete ? null : (
        <p className="m-0 text-text-2">
          phlo knows the rest once the package is in the project.
        </p>
      )}
      <FileChanges
        files={change.settings}
        title={(files) => `The project’s settings, in ${files}`}
      />
    </div>
  )
}

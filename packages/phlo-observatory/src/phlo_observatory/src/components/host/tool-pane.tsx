/** One tool: how it stands, what adding or removing it changes, and the button that does it. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { ByAdmins } from '@/components/host/ask-block'
import { HostProgress } from '@/components/host/change-dialog'
import { NotSeen } from '@/components/host/not-seen'
import { OpenTool, ToolDown, useAddress } from '@/components/host/open-tool'
import { ToolChanges } from '@/components/host/tool-change'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, ListPad, PickHeader } from '@/components/ui/split'
import { markOf } from '@/lib/marks'
import {
  canChange,
  caution,
  groupTitle,
  obstacle,
  state,
  wayTo,
} from '@/lib/tools'
import { useHostJob } from '@/lib/use-host-job'
import type { Steps } from '@/components/activity/cause'
import type { Tool, ToolChangeLook } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

type Asked = ReturnType<typeof useHostJob>

export function ToolPane({
  env,
  tool,
  change,
  helperRuns,
  onBusy,
  ...steps
}: Steps & {
  env: Env
  tool: Tool
  change: ToolChangeLook | null
  helperRuns: boolean
  /** The page keeps still while a change goes on. */
  onBusy: (busy: boolean) => void
}) {
  const router = useRouter()
  const work = useHostJob(env, () => void router.invalidate())
  React.useEffect(() => {
    onBusy(work.busy)
    return () => onBusy(false)
  }, [onBusy, work.busy])
  const less = caution(tool)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(state(tool).tone)} />}
        title={tool.title}
        {...steps}
        actions={
          <>
            {canChange(tool) && !work.busy ? (
              <AddOrRemove
                tool={tool}
                change={change}
                work={work}
                helperRuns={helperRuns}
              />
            ) : null}
            <OpenTool tool={tool} env={env} />
          </>
        }
      >
        {tool.does}
        {less ? ` ${less.label}: ${less.words}` : ''}
      </PickHeader>
      <Facts tool={tool} />
      <ToolDown tool={tool} env={env} />
      <Work tool={tool} work={work} />
      {work.busy ? null : (
        <Change
          env={env}
          tool={tool}
          change={change}
          work={work}
          helperRuns={helperRuns}
        />
      )}
    </>
  )
}

function Facts({ tool }: { tool: Tool }) {
  const address = useAddress(tool)
  return (
    <FactStrip
      items={[
        ['Here', state(tool).words],
        ['For', groupTitle(tool)],
        tool.only_package
          ? ['Runs', 'Nothing of its own']
          : ['Service', tool.service],
        [
          'Where it opens',
          tool.only_package
            ? tool.page
              ? 'In these pages, under Sources'
              : 'In the project’s pipelines and settings'
            : tool.page
              ? 'In these pages'
              : tool.port
                ? (tool.running && address) || `Port ${tool.port}`
                : tool.web_page
                  ? 'In the browser, once it is added'
                  : 'It works in the background',
        ],
      ]}
    />
  )
}

/** Asks for the change, or null while it cannot be made. */
function starter(
  tool: Tool,
  change: ToolChangeLook | null,
  work: Asked,
  helperRuns: boolean,
) {
  const result = change?.result
  if (!helperRuns || !result || obstacle(result) !== null) return null
  return () =>
    void work.ask({
      kind: tool.added ? 'tools.remove' : 'tools.add',
      details: { name: tool.name },
    })
}

function AddOrRemove({
  tool,
  change,
  work,
  helperRuns,
}: {
  tool: Tool
  change: ToolChangeLook | null
  work: Asked
  helperRuns: boolean
}) {
  const start = starter(tool, change, work, helperRuns)
  return (
    <Button
      variant={tool.added ? 'outline' : 'default'}
      disabled={!start}
      onClick={() => start?.()}
    >
      {`${tool.added ? 'Remove' : 'Add'} ${tool.title}`}
    </Button>
  )
}

/** How the adding or removing goes that was started here. */
function Work({
  tool: { title },
  work: { job, busy, away, error },
}: {
  tool: Tool
  work: Asked
}) {
  const adds = React.useRef(true)
  if (job) adds.current = job.kind === 'tools.add'
  if (error)
    return (
      <Notice tone="bad" strip>
        {error}
      </Notice>
    )
  return busy || job ? (
    <ListPad className="border-b border-line">
      <HostProgress
        job={job}
        away={away}
        doing={adds.current ? `Adding ${title}` : `Removing ${title}`}
        done={adds.current ? `${title} is in.` : `${title} is out.`}
      />
    </ListPad>
  ) : null
}

/** What to do next with a tool that has no page of its own to open. */
function Guide({ tool }: { tool: Tool }) {
  if (!tool.guide) return null
  return (
    <Block title={tool.added ? 'What to do next' : 'Once it is in'}>
      <p className="m-0 text-text-2">
        <a
          href={tool.guide}
          target="_blank"
          rel="noreferrer"
          className="underline"
        >
          How to use {tool.title}
        </a>
      </p>
    </Block>
  )
}

function Change({
  env,
  tool,
  change,
  work,
  helperRuns,
}: {
  env: Env
  tool: Tool
  change: ToolChangeLook | null
  work: Asked
  helperRuns: boolean
}) {
  if (tool.comes_along)
    return (
      <>
        <Notice strip>
          Another package of this project brought it, so it stays.
        </Notice>
        <Guide tool={tool} />
      </>
    )
  if (!canChange(tool))
    return (
      <Notice strip>
        {tool.no_use}{' '}
        {tool.works_on.length ? (
          <>
            <Link to="/upgrades/move" search={{ env }} className="underline">
              {wayTo(tool)}
            </Link>{' '}
            to use it.
          </>
        ) : null}
      </Notice>
    )
  if (!change) return null
  if (!change.result)
    return (
      <ListPad>
        <NotSeen
          what={`what ${tool.added ? 'removing' : 'adding'} ${tool.title} changes`}
          look={change}
        />
      </ListPad>
    )
  return (
    <>
      <Guide tool={tool} />
      <ToolChanges tool={tool} change={change.result} />
      <ByAdmins
        command={`phlo services ${tool.added ? 'remove' : 'add'} ${tool.name}`}
        helperRuns={helperRuns}
        onRun={starter(tool, change, work, helperRuns)}
      />
    </>
  )
}

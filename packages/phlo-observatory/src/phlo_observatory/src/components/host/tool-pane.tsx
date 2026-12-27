/** One tool: how it stands, what adding or removing it changes, and the button that does it. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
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

/** What someone gets from the tool, and what they do before it is of use. */
function Use({ tool }: { tool: Tool }) {
  const { shows, first, first_command: command, guide } = tool
  return (
    <>
      {shows ? (
        <Block title={tool.added ? 'What you see' : 'What you will see'}>
          <p className="m-0 text-text-2">{shows}</p>
        </Block>
      ) : null}
      {first || guide ? (
        <Block
          title={tool.added ? 'What to do first' : 'What to do once it is in'}
        >
          <div className="flex flex-col gap-2 text-text-2">
            {first ? <p className="m-0">{first}</p> : null}
            {command ? <FirstCommand tool={tool} command={command} /> : null}
            {guide ? (
              <a
                href={guide}
                target="_blank"
                rel="noreferrer"
                className="self-start underline"
              >
                How to use {tool.title}
              </a>
            ) : null}
          </div>
        </Block>
      ) : null}
    </>
  )
}

/** It can only run once the tool is there. */
function FirstCommand({ tool, command }: { tool: Tool; command: string }) {
  return tool.added ? (
    <CommandLine
      command={command}
      as={{
        kind: 'tools.first',
        details: { name: tool.name },
        first: tool.first ? [tool.first] : undefined,
      }}
    />
  ) : (
    <code className="font-mono text-[12px]">{command}</code>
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
        <Use tool={tool} />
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
      <Use tool={tool} />
      <ToolChanges tool={tool} change={change.result} />
      <ByAdmins
        command={`phlo services ${tool.added ? 'remove' : 'add'} ${tool.name}`}
        helperRuns={helperRuns}
        onRun={starter(tool, change, work, helperRuns)}
      />
    </>
  )
}

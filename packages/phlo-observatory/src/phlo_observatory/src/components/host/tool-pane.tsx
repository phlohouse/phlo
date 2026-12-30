/** One tool: how it stands, what adding or removing it changes, and the button that does it. */
import { Link } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { ByAdmins } from '@/components/host/ask-block'
import { NotSeen } from '@/components/host/not-seen'
import { OpenTool, ToolDown, useWebPage } from '@/components/host/open-tool'
import { ToolChanges } from '@/components/host/tool-change'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, ListPad, PickHeader } from '@/components/ui/split'
import { JobStrip, useJobAbout } from '@/components/work/strip'
import { markOf } from '@/lib/marks'
import {
  canChange,
  caution,
  groupTitle,
  obstacle,
  state,
  wayTo,
} from '@/lib/tools'
import { useStart } from '@/lib/use-work'
import type { Steps } from '@/components/activity/cause'
import type { Tool, ToolChangeLook } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

type Starting = ReturnType<typeof useStart>

export function ToolPane({
  env,
  tool,
  change,
  helperRuns,
  ...steps
}: Steps & {
  env: Env
  tool: Tool
  change: ToolChangeLook | null
  helperRuns: boolean
}) {
  const starting = useStart(env)
  const going = useJobAbout(
    env,
    ({ kind, details }) =>
      kind.startsWith('tools.') && details.name === tool.name,
  )
  const less = caution(tool)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(state(tool).tone)} />}
        title={tool.title}
        {...steps}
        actions={
          <>
            {canChange(tool) && !going ? (
              <AddOrRemove
                tool={tool}
                change={change}
                starting={starting}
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
      {going ? <JobStrip env={env} {...going} /> : null}
      {starting.error ? (
        <Notice tone="bad" strip>
          {starting.error}
        </Notice>
      ) : null}
      <Facts tool={tool} />
      {going ? null : <ToolDown tool={tool} env={env} />}
      {tool.no_use ? null : <Use tool={tool} />}
      {going ? null : (
        <Change
          env={env}
          tool={tool}
          change={change}
          starting={starting}
          helperRuns={helperRuns}
        />
      )}
    </>
  )
}

function Facts({ tool }: { tool: Tool }) {
  const address = useWebPage(tool.service)?.address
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
              ? `In these pages, under ${tool.page.startsWith('/sources') ? 'Sources' : tool.title}`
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
  starting: Starting,
  helperRuns: boolean,
) {
  const result = change?.result
  if (!helperRuns || starting.busy || !result || obstacle(result) !== null)
    return null
  return () =>
    void starting.start({
      kind: tool.added ? 'tools.remove' : 'tools.add',
      details: { name: tool.name },
    })
}

function AddOrRemove({
  tool,
  change,
  starting,
  helperRuns,
}: {
  tool: Tool
  change: ToolChangeLook | null
  starting: Starting
  helperRuns: boolean
}) {
  const start = starter(tool, change, starting, helperRuns)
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
        first: [`This makes ${tool.title} ready to use.`],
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
  starting,
  helperRuns,
}: {
  env: Env
  tool: Tool
  change: ToolChangeLook | null
  starting: Starting
  helperRuns: boolean
}) {
  if (tool.comes_along)
    return (
      <Notice strip>
        Another package of this project brought it, so it stays.
      </Notice>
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
      <ToolChanges tool={tool} change={change.result} />
      <ByAdmins
        command={`phlo services ${tool.added ? 'remove' : 'add'} ${tool.name}`}
        helperRuns={helperRuns}
        onRun={starter(tool, change, starting, helperRuns)}
      />
    </>
  )
}

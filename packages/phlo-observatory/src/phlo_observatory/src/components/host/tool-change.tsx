/** What adding or removing a tool changes, and what it leaves alone. */
import { Link } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { Bullets } from '@/components/host/change-dialog'
import { FileChanges } from '@/components/host/file-changes'
import { PointList } from '@/components/host/points'
import { Notice } from '@/components/ui/notice'
import { Block, BlockPair } from '@/components/ui/split'
import { obstacle, points } from '@/lib/tools'
import type { Tool, ToolChange } from '@/lib/data/api/tools'

export function ToolChanges({
  tool,
  change,
}: {
  tool: Tool
  change: ToolChange
}) {
  const { settings, needs, complete } = change
  const why = obstacle(change)
  return (
    <>
      {why ? (
        <Notice tone="bad" strip className="flex flex-col gap-2">
          <span>
            {why}
            {change.taken_ports.length
              ? ` Stop that program, or give ${tool.title} another port in the project’s settings. This shows the ports in use:`
              : null}
          </span>
          {change.taken_ports.length ? (
            <CommandLine command="phlo services ports" />
          ) : null}
        </Notice>
      ) : null}
      {needs.length ? (
        <Notice tone="warn" strip className="flex flex-col gap-2">
          <span>
            {tool.title} only starts once these are filled in. Save them under{' '}
            <Link
              to="/passwords"
              search={(before) => ({ env: before.env })}
              className="underline"
            >
              Passwords
            </Link>
            .
          </span>
          <Bullets
            points={needs.map(
              ({ setting, description }) => `${setting}: ${description}`,
            )}
          />
        </Notice>
      ) : null}
      <Block
        title={tool.added ? 'What removing it changes' : 'What will change'}
      >
        <div className="flex flex-col gap-2">
          <PointList points={points(tool, change)} />
          {complete ? null : (
            <p className="m-0 text-text-2">
              phlo knows the rest once the package is in the project.
            </p>
          )}
          <FileChanges
            files={settings}
            title={(files) => `The project’s settings, in ${files}`}
          />
        </div>
      </Block>
      <BlockPair>
        <Block title="What stays the same">
          <Bullets
            points={[
              'Your tables, and who can see what in them.',
              change.removes_packages.length
                ? 'Your models.'
                : 'Your models and pipelines.',
              ...(tool.added && tool.keeps ? [tool.keeps] : []),
            ]}
          />
        </Block>
        <Block title="If you change your mind">
          <p className="m-0 text-text-2">
            {tool.added
              ? 'Add it again from this page at any time.'
              : `Remove it from this page at any time. ${tool.keeps ?? ''}`}
          </p>
        </Block>
      </BlockPair>
    </>
  )
}

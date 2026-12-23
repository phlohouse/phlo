/** What adding or removing a tool changes, and what it leaves alone. */
import { Bullets } from '@/components/host/change-dialog'
import { PointList } from '@/components/host/points'
import { TextDiff } from '@/components/phlo/text-diff'
import { Fold } from '@/components/ui/fold'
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
        <Notice tone="bad" strip>
          {why} Stop that program, or give {tool.title} another port with{' '}
          <code>phlo services ports</code>.
        </Notice>
      ) : null}
      {needs.length ? (
        <Notice tone="warn" strip className="flex flex-col gap-2">
          <span>
            {tool.title} only starts once these are filled in. Set them on the
            lakehouse’s computer with <code>phlo secrets set</code>.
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
          <PointList points={points(change)} />
          {complete ? null : (
            <p className="m-0 text-text-2">
              phlo knows the rest once the package is in the project.
            </p>
          )}
          {settings ? (
            <Fold title="phlo.yaml, the project’s settings">
              <TextDiff
                path="phlo.yaml"
                before={settings.before}
                content={settings.after}
              />
            </Fold>
          ) : null}
        </div>
      </Block>
      <BlockPair>
        <Block title="What stays the same">
          <Bullets
            points={[
              'Your tables, and who can see what in them.',
              'Your models and pipelines.',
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

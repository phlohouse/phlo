/** What adding or removing a tool changes, and what it leaves alone. */
import { Panel } from '@/components/activity/panel'
import { Bullets } from '@/components/host/change-dialog'
import { Dot } from '@/components/phlo/status'
import { TextDiff } from '@/components/phlo/text-diff'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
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
        <Notice tone="bad">
          {why} Stop that program, or give {tool.title} another port with{' '}
          <code>phlo services ports</code>.
        </Notice>
      ) : null}
      {needs.length ? (
        <Notice tone="warn" className="flex flex-col gap-2">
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
      <Panel className="flex flex-col gap-3 p-5">
        <Heading level={2}>
          {tool.added ? 'What removing it changes' : 'What will change'}
        </Heading>
        {points(change).map(({ key, words, more, tone }) => (
          <div key={key} className="flex items-baseline gap-2.5 text-[13px]">
            <Dot tone={tone} />
            <span className="min-w-0">
              {words}
              {more ? (
                <span className="block text-[12.5px] text-muted-foreground">
                  {more}
                </span>
              ) : null}
            </span>
          </div>
        ))}
        {complete ? null : (
          <p className="m-0 text-[13px] text-text-2">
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
      </Panel>
      <Panel className="flex flex-col gap-3 p-5">
        <Heading level={2}>What stays the same</Heading>
        <Bullets
          points={[
            'Your tables, and who can see what in them.',
            'Your models and pipelines.',
            ...(tool.added && tool.keeps ? [tool.keeps] : []),
          ]}
        />
      </Panel>
      <section className="flex flex-col gap-1.5">
        <Heading level={2}>If you change your mind</Heading>
        <p className="m-0 text-[13px] text-text-2">
          {tool.added
            ? 'Add it again from this page at any time.'
            : `Remove it from this page at any time. ${tool.keeps ?? ''}`}
        </p>
      </section>
    </>
  )
}

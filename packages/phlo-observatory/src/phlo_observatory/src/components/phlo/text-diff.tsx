/** Shows what changes in a text, line by line, with a few lines around each change. */
import { diffLines, hunks } from '@/lib/line-diff'
import { lineWords } from '@/lib/changes'
import { cn } from '@/lib/utils'
import { Panel } from '@/components/activity/panel'
import { Heading } from '@/components/ui/heading'
import type { DiffLine } from '@/lib/line-diff'
import type * as React from 'react'

const looks: Record<DiffLine['kind'], string> = {
  same: 'border-transparent text-text-2',
  added: 'border-ok-bar bg-ok-soft text-ok-ink',
  removed: 'border-bad bg-bad-soft text-bad-ink',
}
const marks: Record<DiffLine['kind'], string> = {
  same: '',
  added: 'New: ',
  removed: 'Gone: ',
}

export function TextDiff({
  path,
  before,
  content,
  actions,
}: {
  path: string
  /** A new file has none. */
  before: string | null
  content: string
  actions?: React.ReactNode
}) {
  const lines = diffLines(before ?? '', content)
  const count = (kind: DiffLine['kind']) =>
    lines.filter((line) => line.kind === kind).length
  const parts = before === null ? [lines] : hunks(lines)
  return (
    <Panel className="shrink-0 overflow-hidden">
      <div className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-[18px] py-1.5">
        <Heading level={3}>
          {before === null
            ? 'A new file'
            : lineWords(count('added'), count('removed')) || 'No line changes'}
        </Heading>
        <span className="ml-auto min-w-0 truncate font-mono text-[12.5px] text-muted-foreground">
          {path}
        </span>
        {actions}
      </div>
      {parts.map((part, index) => (
        <div
          key={index}
          className={cn(
            'max-h-[60dvh] overflow-auto py-2',
            index > 0 && 'border-t border-line',
          )}
        >
          <ol
            aria-label={`Lines of ${path}`}
            className="m-0 w-max min-w-full list-none p-0 font-mono text-[12.5px] leading-[22px]"
          >
            {part.map((line) => (
              <li
                key={`${line.before}:${line.after}`}
                className={cn('flex border-l-2 pr-4', looks[line.kind])}
              >
                <span
                  aria-hidden
                  className="w-12 shrink-0 pr-4 text-right text-faint select-none"
                >
                  {line.after ?? line.before}
                </span>
                <span className="sr-only">{marks[line.kind]}</span>
                <span className="whitespace-pre">{line.text || ' '}</span>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </Panel>
  )
}

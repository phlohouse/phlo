/** SQL to read, in the editor's colours, for the places that need no editor. */
import * as React from 'react'
import { PostgreSQL } from '@codemirror/lang-sql'
import { highlightCode, tagHighlighter, tags } from '@lezer/highlight'
import { cn } from '@/lib/utils'

const colours = tagHighlighter([
  { tag: [tags.lineComment, tags.blockComment], class: 'text-faint' },
  { tag: [tags.string, tags.special(tags.string)], class: 'text-ok-text' },
  { tag: [tags.number, tags.bool, tags.null], class: 'text-warn-ink' },
  {
    tag: [tags.keyword, tags.operatorKeyword, tags.typeName],
    class: 'text-code-kw',
  },
])

export function SqlText({
  children: sql,
  className,
}: {
  children: string
  className?: string
}) {
  const parts = React.useMemo(() => {
    const found: Array<React.ReactNode> = []
    highlightCode(
      sql,
      PostgreSQL.language.parser.parse(sql),
      colours,
      (text, look) =>
        found.push(
          look ? (
            <span key={found.length} className={look}>
              {text}
            </span>
          ) : (
            text
          ),
        ),
      () => found.push('\n'),
    )
    return found
  }, [sql])
  return (
    <pre
      className={cn(
        'm-0 overflow-x-auto px-3 py-2.5 font-mono text-[12.5px] leading-5 text-foreground',
        className,
      )}
    >
      {parts}
    </pre>
  )
}

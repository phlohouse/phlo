/** What Observatory says about something that happened: in a line, or in a box when it matters more. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

type Tone = 'bad' | 'warn' | 'ok' | 'info' | 'quiet'

const words: Record<Tone, string> = {
  bad: 'text-bad-text',
  warn: 'text-warn-ink',
  ok: 'text-ok-text',
  info: 'text-text-2',
  quiet: 'text-muted-foreground',
}

const boxes: Record<Tone, string> = {
  bad: 'bg-bad-wash text-bad-ink',
  warn: 'bg-warn-wash text-warn-ink',
  ok: 'bg-ok-wash text-ok-ink',
  info: 'bg-info-soft text-foreground',
  quiet: 'bg-sunken text-text-2',
}

type SaidProps = React.ComponentProps<'div'> & {
  /** Bad ones interrupt people who listen to the page. The others wait their turn. */
  tone?: Tone
  /** A span goes inside a line, and a div holds more than text. */
  as?: 'p' | 'div' | 'span' | 'li'
}

const isSaid = (children: React.ReactNode) =>
  children !== null && children !== undefined && children !== ''

/** A line of text: an error under a form, or how far something is. */
export function Said({
  tone = 'quiet',
  as = 'p',
  className,
  ...props
}: SaidProps) {
  const Tag = as as 'div'
  return isSaid(props.children) ? (
    <Tag
      role={tone === 'bad' ? 'alert' : 'status'}
      className={cn(
        'm-0 text-[13px] leading-normal [overflow-wrap:anywhere]',
        words[tone],
        className,
      )}
      {...props}
    />
  ) : null
}

/** The same in a box, for what someone must not miss. */
export function Notice({
  tone = 'info',
  as = 'div',
  strip = false,
  className,
  ...props
}: SaidProps & {
  /** Runs from edge to edge, above or below what it is about. */
  strip?: boolean
}) {
  const Tag = as as 'div'
  return isSaid(props.children) ? (
    <Tag
      role={tone === 'bad' ? 'alert' : 'status'}
      className={cn(
        'm-0 text-[13px] leading-normal [overflow-wrap:anywhere]',
        strip
          ? 'shrink-0 border-y border-line px-4 py-2 @two/page:px-5'
          : 'rounded-lg px-3 py-2',
        boxes[tone],
        className,
      )}
      {...props}
    />
  ) : null
}

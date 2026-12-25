/** The parts of a chat: who said something, what they said, and a line between two moments. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

/** One thing that was said. What the person said themselves sits at the end of the line. */
export function Message({
  className,
  align = 'start',
  ...props
}: React.ComponentProps<'div'> & { align?: 'start' | 'end' }) {
  return (
    <div
      data-slot="message"
      data-align={align}
      className={cn(
        'group/message relative flex w-full min-w-0 gap-2 text-[13px] data-[align=end]:flex-row-reverse',
        className,
      )}
      {...props}
    />
  )
}

export function MessageContent({
  className,
  ...props
}: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="message-content"
      className={cn(
        'flex w-full min-w-0 flex-col gap-2 leading-normal wrap-break-word group-data-[align=end]/message:*:data-slot:self-end',
        className,
      )}
      {...props}
    />
  )
}

export function Bubble({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="bubble"
      className={cn(
        'w-fit max-w-[80%] min-w-0 overflow-hidden rounded-xl bg-muted px-3 py-2 leading-relaxed wrap-break-word whitespace-pre-wrap',
        className,
      )}
      {...props}
    />
  )
}

/** A few words on a line across the chat, such as the day. */
export function Marker({
  className,
  children,
  ...props
}: React.ComponentProps<'div'>) {
  return (
    <div
      data-slot="marker"
      className={cn(
        'flex min-h-4 w-full items-center gap-3 text-xs text-muted-foreground before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line',
        className,
      )}
      {...props}
    >
      <span className="min-w-0 text-center wrap-break-word">{children}</span>
    </div>
  )
}

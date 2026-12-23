/** Provides styled text input and textarea controls. */
import { Input as InputPrimitive } from '@base-ui/react/input'
import { Field as FieldPrimitive } from '@base-ui/react/field'
import { SearchIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type * as React from 'react'

function Input({
  className,
  ...props
}: React.ComponentProps<typeof InputPrimitive>) {
  return (
    <InputPrimitive
      data-slot="input"
      className={cn(
        'h-9 w-full min-w-0 rounded-lg border border-input bg-card px-3 text-sm lg:h-7 lg:px-2.5 lg:text-[13px] text-foreground outline-none placeholder:text-faint',
        'focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-primary-soft focus-visible:outline-none',
        'disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-bad',
        className,
      )}
      {...props}
    />
  )
}

function Textarea({ className, ...props }: React.ComponentProps<'textarea'>) {
  return (
    <FieldPrimitive.Control
      render={<textarea {...props} />}
      data-slot="textarea"
      className={cn(
        'w-full resize-none rounded-lg border border-input bg-card px-3 py-2.5 text-sm leading-normal text-foreground outline-none placeholder:text-faint',
        'focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-primary-soft focus-visible:outline-none',
        className,
      )}
    />
  )
}

/** Finds something in a list, as someone types. Name it with an aria-label. */
function SearchInput({
  className,
  ...props
}: React.ComponentProps<typeof InputPrimitive>) {
  return (
    <span className={cn('relative block w-full min-w-0', className)}>
      <SearchIcon
        aria-hidden
        className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
      />
      <Input
        type="search"
        className="h-8 pl-8 text-[13px] lg:pl-8"
        {...props}
      />
    </span>
  )
}

/** An input without a frame, for a place that is one already, such as the top of the search. */
function BareInput({ className, ...props }: React.ComponentProps<'input'>) {
  return (
    <input
      className={cn(
        'min-w-0 border-0 bg-transparent text-foreground outline-none placeholder:text-faint',
        className,
      )}
      {...props}
    />
  )
}

/** The browser's own file picker. The page opens it from a button or a place to drop files. */
function FileInput({
  shown = false,
  ...props
}: Omit<React.ComponentProps<'input'>, 'type' | 'className'> & {
  /** In a form, where people press it themselves. */
  shown?: boolean
}) {
  return (
    <input
      {...props}
      type="file"
      className={cn(
        shown
          ? 'min-w-0 text-[12.5px] file:mr-3 file:h-8 file:rounded-lg file:border file:border-border file:bg-raised file:px-3'
          : 'sr-only',
      )}
      tabIndex={shown ? undefined : -1}
    />
  )
}

export { BareInput, FileInput, Input, SearchInput, Textarea }

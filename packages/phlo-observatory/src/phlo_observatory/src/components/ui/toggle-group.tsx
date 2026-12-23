/** Provides toggle-group and segmented-choice controls. */
import { ToggleGroup as ToggleGroupPrimitive } from '@base-ui/react/toggle-group'
import { Toggle as TogglePrimitive } from '@base-ui/react/toggle'
import { cn } from '@/lib/utils'
import type * as React from 'react'

/** Segmented control (the "seg" from the design): 24 h / 7 d / 30 d, List / Timeline… */
function ToggleGroup({
  className,
  ...props
}: React.ComponentProps<typeof ToggleGroupPrimitive>) {
  return (
    <ToggleGroupPrimitive
      data-slot="toggle-group"
      className={cn(
        'inline-flex rounded-lg border border-border bg-raised p-0.5',
        className,
      )}
      {...props}
    />
  )
}

function ToggleGroupItem({
  className,
  ...props
}: React.ComponentProps<typeof TogglePrimitive>) {
  return (
    <TogglePrimitive
      data-slot="toggle-group-item"
      className={cn(
        // A touch target on phones, and as low as a button on desktop
        'h-9 cursor-pointer rounded-md px-3 text-[13px] text-text-3 outline-none lg:h-[22px] lg:px-2',
        'data-[pressed]:bg-card data-[pressed]:text-foreground data-[pressed]:shadow-[0_0_0_1px_var(--border)]',
        'focus-visible:outline-2 focus-visible:outline-ring',
        className,
      )}
      {...props}
    />
  )
}

/** A single-choice segmented control with a plain string value. */
function Segmented<T extends string>({
  value,
  onValueChange,
  options,
  fills = false,
  className,
  'aria-label': ariaLabel,
}: {
  value: T
  onValueChange: (v: T) => void
  options: ReadonlyArray<{ value: T; label: React.ReactNode }>
  /** Takes the whole width it is given. */
  fills?: boolean
  className?: string
  'aria-label'?: string
}) {
  return (
    <ToggleGroup
      aria-label={ariaLabel}
      className={cn(fills && 'flex', className)}
      value={[value]}
      onValueChange={(next) => {
        const v = next[0] as T | undefined
        if (v) onValueChange(v)
      }}
    >
      {options.map((o) => (
        <ToggleGroupItem
          key={o.value}
          value={o.value}
          className={cn(fills && 'flex-1')}
        >
          {o.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

export { ToggleGroup, ToggleGroupItem, Segmented }

/** Provides an accessible typed single-value select control. */
import { Select as SelectPrimitive } from '@base-ui/react/select'
import { CheckIcon, ChevronDownIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type * as React from 'react'

type Option<T extends string> = { value: T; label: React.ReactNode }

/** A simple single-value select on Base UI. */
function Select<T extends string>({
  value,
  defaultValue,
  name,
  required,
  onValueChange,
  options,
  className,
  size = 'default',
  id,
  disabled,
  'aria-label': ariaLabel,
}: {
  value?: T
  /** In a form that reads its fields when it is sent, with a name. */
  defaultValue?: T
  name?: string
  required?: boolean
  onValueChange?: (v: T) => void
  options: ReadonlyArray<Option<T>>
  className?: string
  /** Small ones go in toolbars and tables. */
  size?: 'default' | 'sm'
  id?: string
  disabled?: boolean
  'aria-label'?: string
}) {
  return (
    <SelectPrimitive.Root
      value={value}
      defaultValue={defaultValue}
      name={name}
      required={required}
      disabled={disabled}
      onValueChange={(v) => {
        if (v != null) onValueChange?.(v)
      }}
      items={options.map((o) => ({ value: o.value, label: o.label }))}
    >
      <SelectPrimitive.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          'flex h-9 w-full cursor-pointer items-center gap-2 rounded-lg border border-input bg-card px-3 text-left text-sm lg:h-7 lg:px-2.5 lg:text-[13px] text-foreground outline-none',
          'disabled:cursor-not-allowed data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50',
          size === 'sm' &&
            'h-7 rounded-md px-2 text-[12.5px] lg:h-6 lg:px-2 lg:text-[12.5px]',
          'focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-primary-soft',
          className,
        )}
      >
        <SelectPrimitive.Value className="min-w-0 flex-1 truncate" />
        <SelectPrimitive.Icon className="text-muted-foreground">
          <ChevronDownIcon className="size-3.5" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Positioner
          sideOffset={6}
          className="z-50"
          alignItemWithTrigger={false}
        >
          <SelectPrimitive.Popup className="max-h-[min(24rem,var(--available-height))] min-w-[var(--anchor-width)] overflow-y-auto rounded-xl border border-border-card bg-popover p-1.5 shadow-dialog outline-none">
            <SelectPrimitive.List>
              {options.map((o) => (
                <SelectPrimitive.Item
                  key={o.value}
                  value={o.value}
                  className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] outline-none select-none data-[highlighted]:bg-soft"
                >
                  <SelectPrimitive.ItemText className="flex-1">
                    {o.label}
                  </SelectPrimitive.ItemText>
                  <SelectPrimitive.ItemIndicator>
                    <CheckIcon className="size-3.5 text-primary" />
                  </SelectPrimitive.ItemIndicator>
                </SelectPrimitive.Item>
              ))}
            </SelectPrimitive.List>
          </SelectPrimitive.Popup>
        </SelectPrimitive.Positioner>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  )
}

export { Select }

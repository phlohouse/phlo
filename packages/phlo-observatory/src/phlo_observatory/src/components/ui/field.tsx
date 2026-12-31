/** Provides labelled form-field and help-text primitives. */
import { Field as FieldPrimitive } from '@base-ui/react/field'
import { cn } from '@/lib/utils'
import type * as React from 'react'

/** Label + control + help text, built on Base UI Field so labels and descriptions are wired up for screen readers. */
function Field({
  className,
  ...props
}: React.ComponentProps<typeof FieldPrimitive.Root>) {
  return (
    <FieldPrimitive.Root
      data-slot="field"
      className={cn('flex flex-col gap-1.5', className)}
      {...props}
    />
  )
}

function FieldLabel({
  className,
  optional,
  children,
  ...props
}: React.ComponentProps<typeof FieldPrimitive.Label> & { optional?: boolean }) {
  return (
    <FieldPrimitive.Label
      data-slot="field-label"
      className={cn('text-[13.5px] font-medium text-foreground', className)}
      {...props}
    >
      {children}
      {optional ? (
        <span className="ml-1 font-normal text-muted-foreground">optional</span>
      ) : null}
    </FieldPrimitive.Label>
  )
}

function FieldDescription({
  className,
  ...props
}: React.ComponentProps<typeof FieldPrimitive.Description>) {
  return (
    <FieldPrimitive.Description
      data-slot="field-description"
      className={cn(
        'text-[12.5px] leading-snug text-muted-foreground',
        className,
      )}
      {...props}
    />
  )
}

/** Why the field is wrong. It shows while the field is `invalid`, and is read out with it. */
function FieldError({
  className,
  children,
  ...props
}: React.ComponentProps<typeof FieldPrimitive.Error>) {
  return children ? (
    <FieldPrimitive.Error
      match
      data-slot="field-error"
      className={cn('text-[12.5px] leading-snug text-bad-text', className)}
      {...props}
    >
      {children}
    </FieldPrimitive.Error>
  ) : null
}

function Label({ className, ...props }: React.ComponentProps<'label'>) {
  return (
    // reason: This generic primitive's consumer supplies the associated control.
    // eslint-disable-next-line jsx-a11y/label-has-associated-control
    <label
      data-slot="label"
      className={cn('text-[13.5px] font-medium text-foreground', className)}
      {...props}
    />
  )
}

/** The name of a control, and the control: above it, or beside it in a toolbar. */
function Labelled({
  label,
  beside = false,
  className,
  children,
  ...props
}: React.ComponentProps<'label'> & {
  label: React.ReactNode
  beside?: boolean
}) {
  return (
    // reason: Its children hold the control.

    <label
      className={cn(
        'flex min-w-0 text-[13px]',
        beside
          ? 'items-center gap-2 text-muted-foreground'
          : 'flex-col gap-1.5 text-foreground',
        className,
      )}
      {...props}
    >
      <span>{label}</span>
      {children}
    </label>
  )
}

export { Labelled, Field, FieldLabel, FieldDescription, FieldError, Label }

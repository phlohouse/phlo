/** Provides styled button variants backed by Base UI. */
import { Button as ButtonPrimitive } from '@base-ui/react/button'
import { cva } from 'class-variance-authority'
import { cn } from '@/lib/utils'
import type * as React from 'react'
import type { VariantProps } from 'class-variance-authority'

const buttonStyles = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg text-[13.5px] font-medium transition-colors outline-none select-none cursor-pointer disabled:pointer-events-none disabled:opacity-45 data-[disabled]:pointer-events-none data-[disabled]:opacity-45 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
  {
    variants: {
      variant: {
        default:
          'bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground',
        outline:
          'border border-border bg-raised font-normal text-text-2 hover:bg-soft hover:text-foreground',
        secondary:
          'bg-soft font-normal text-text-2 hover:bg-nav-on hover:text-foreground',
        ghost: 'font-normal text-text-3 hover:bg-soft hover:text-foreground',
        destructive:
          'border border-bad-line bg-raised font-normal text-bad-text hover:bg-bad-wash hover:text-bad-text',
        link: 'justify-start font-normal text-link underline-offset-4 hover:underline',
        /** One of several filters or choices. It is filled while it is on. */
        chip: 'rounded-full border border-border bg-card font-normal text-text-2 hover:bg-soft aria-pressed:border-foreground aria-pressed:bg-foreground aria-pressed:text-background',
        /** One of the views of a page, in a row of them. */
        tab: 'rounded-md border border-transparent font-normal text-text-3 hover:bg-soft aria-selected:border-border aria-selected:bg-soft aria-selected:text-foreground',
        /** A line in a list to pick from. */
        item: 'w-full min-w-0 justify-start rounded-lg text-left font-normal whitespace-normal text-text-2 hover:bg-soft hover:text-foreground aria-pressed:bg-nav-on aria-pressed:text-foreground aria-[current=true]:bg-nav-on aria-[current=true]:text-foreground aria-selected:bg-nav-on aria-selected:text-foreground',
        /** Below a list, for the rest of it. */
        more: 'w-full justify-start rounded-none border-t border-line font-normal text-link hover:bg-soft',
        /** Only the behaviour of a button, for a place that draws itself, such as a cell of a chart. */
        bare: 'justify-start font-normal whitespace-normal text-left',
      },
      size: {
        default: 'h-8 px-3 lg:h-7 lg:px-2.5 lg:text-[13px]',
        sm: 'h-7 px-2.5 text-[13px] lg:h-6 lg:px-2 lg:text-[12.5px]',
        xs: 'h-6 rounded-md px-2 text-[12.5px]',
        lg: 'h-9 px-4 text-sm',
        icon: 'size-8 lg:size-7',
        'icon-sm': 'size-7',
        'icon-xs': 'size-6 rounded-md',
        chip: 'h-9 px-3 text-[13px] lg:h-7',
        tab: 'h-9 px-3 text-[13px] lg:h-7 lg:px-2.5',
        item: 'min-h-8 px-2.5 py-1.5 text-[13px] lg:min-h-7 lg:py-1',
        more: 'min-h-10 px-3 py-2 text-[13px] lg:min-h-7 lg:py-1',
        text: 'text-[13px]',
        none: 'text-[length:inherit]',
      },
    },
    defaultVariants: { variant: 'default' },
  },
)

type Look = VariantProps<typeof buttonStyles>

const usualSize: Partial<
  Record<NonNullable<Look['variant']>, NonNullable<Look['size']>>
> = {
  link: 'text',
  chip: 'chip',
  tab: 'tab',
  item: 'item',
  more: 'more',
  bare: 'none',
}

const buttonVariants = ({
  variant,
  size,
  className,
}: Look & { className?: string } = {}) =>
  buttonStyles({
    className,
    variant,
    size: size ?? (variant ? usualSize[variant] : undefined) ?? 'default',
  })

type ButtonProps = React.ComponentProps<typeof ButtonPrimitive> & Look

function Button({ className, variant, size, ...props }: ButtonProps) {
  return (
    <ButtonPrimitive
      data-slot="button"
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  )
}

export { Button, buttonVariants }

/** What stands beside a page, with a line to drag. On a small screen it goes above or below it. */
import { cn } from '@/lib/utils'
import { sized } from '@/lib/sizes'
import { Heading } from '@/components/ui/heading'
import { ResizeLine } from '@/components/ui/resize'
import type * as React from 'react'

type SideProps = React.ComponentProps<'aside'> & {
  /** What the width that someone drags it to is kept under, so each page has its own. */
  name: string
  /** How wide it is until someone drags it, in pixels. */
  usual?: number
}

const right = {
  pane: {
    panel: '@4xl:w-(--sized) @4xl:border-t-0 @4xl:border-l @4xl:px-4',
    drags: '@4xl:block translate-x-[0.5px]',
  },
  lg: {
    panel:
      '@two/page:w-(--sized) @two/page:overflow-y-auto @two/page:border-t-0 @two/page:border-l @two/page:px-4',
    drags: '@two/page:block translate-x-[0.5px]',
  },
  xl: {
    panel:
      '@5xl/page:w-(--sized) @5xl/page:overflow-y-auto @5xl/page:border-t-0 @5xl/page:border-l @5xl/page:px-4',
    drags: '@5xl/page:block translate-x-[0.5px]',
  },
}

/** On the right: more about the page, or about what was picked in it. */
export function SidePanel({
  name,
  usual = 320,
  from = 'lg',
  className,
  style,
  ...props
}: SideProps & {
  /** The width from which it stands beside the page: of the screen, or of the pane it is in. */
  from?: 'lg' | 'xl' | 'pane'
}) {
  return (
    <>
      <ResizeLine
        name={`side-${name}`}
        label="Width of the panel on the right"
        sizes="after"
        className={right[from].drags}
      />
      <aside
        className={cn(
          'flex min-w-0 shrink-0 flex-col gap-4 border-t border-line px-3 py-3 text-[13px]',
          right[from].panel,
          className,
        )}
        style={{
          ...sized(`side-${name}`, {
            least: '200px',
            usual: `${usual}px`,
            most: '60%',
          }),
          ...style,
        }}
        {...props}
      />
    </>
  )
}

/** One subject in the panel on the right. */
export function SideSection({
  title,
  children,
}: {
  title: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col gap-2.5">
      <Heading level={3}>{title}</Heading>
      {children}
    </section>
  )
}

/** On the left: what there is to pick from. */
export function SideList({
  name,
  usual = 240,
  hides = false,
  className,
  style,
  ...props
}: SideProps & {
  /** A small screen opens it another way. */
  hides?: boolean
}) {
  return (
    <>
      <aside
        className={cn(
          'min-w-0 shrink-0 border-line p-2 @two/page:w-(--sized) @two/page:overflow-y-auto @two/page:border-r @two/page:border-b-0',
          hides ? 'hidden @two/page:block' : 'w-full border-b',
          className,
        )}
        style={{
          ...sized(`list-${name}`, {
            least: '160px',
            usual: `${usual}px`,
            most: '50%',
          }),
          ...style,
        }}
        {...props}
      />
      <ResizeLine
        name={`list-${name}`}
        label="Width of the list on the left"
        sizes="before"
        className="-translate-x-[0.5px] @two/page:block"
      />
    </>
  )
}

/** Defines the root document, metadata, providers, and global error boundaries. */
import {
  HeadContent,
  Outlet,
  Scripts,
  createRootRoute,
} from '@tanstack/react-router'
import { usePane } from '@/lib/panes/context'
import { sizesInitScript } from '@/lib/sizes'
import { ThemeProvider, themeInitScript } from '@/lib/theme'
import { TooltipProvider } from '@/components/ui/menu'
import type { ReactNode } from 'react'
import '@/styles.css'

export const Route = createRootRoute({
  head: () => ({
    meta: [
      { charSet: 'utf-8' },
      {
        name: 'viewport',
        content: 'width=device-width, initial-scale=1, viewport-fit=cover',
      },
      { title: 'phlo · mission control' },
      {
        name: 'description',
        content: 'Mission control for the phlo lakehouse',
      },
    ],
    links: [
      { rel: 'icon', href: '/favicon.svg', type: 'image/svg+xml' },
      { rel: 'icon', href: '/favicon.ico', sizes: 'any' },
      { rel: 'apple-touch-icon', href: '/apple-touch-icon.png' },
    ],
    scripts: [{ children: themeInitScript }, { children: sizesInitScript }],
  }),
  component: RootComponent,
})

function RootComponent() {
  // A page beside another is inside the document already.
  const inPane = usePane() !== null
  if (inPane) return <Outlet />
  return (
    <RootDocument>
      <ThemeProvider>
        <TooltipProvider delay={300}>
          <Outlet />
        </TooltipProvider>
      </ThemeProvider>
    </RootDocument>
  )
}

function RootDocument({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en-GB" suppressHydrationWarning>
      <head>
        <HeadContent />
      </head>
      {/* A dialog lies over all pages, so it goes by the window's width. */}
      <body className="@container/page">
        {children}
        <Scripts />
      </body>
    </html>
  )
}

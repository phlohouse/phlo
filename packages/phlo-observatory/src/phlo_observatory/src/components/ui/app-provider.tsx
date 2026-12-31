/** What an app needs around all its pages: the theme, and one delay for all tooltips. */
import { TooltipProvider } from '@/components/ui/menu'
import { ThemeProvider } from '@/lib/theme'
import type * as React from 'react'

export function AppProvider({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider>
      <TooltipProvider delay={300}>{children}</TooltipProvider>
    </ThemeProvider>
  )
}
